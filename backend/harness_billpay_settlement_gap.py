"""THE REMITTANCE THE SETTLEMENT REPORT NEVER CARRIED — proof, cross-tenant tests, and the lock.

OWNER ASK 2026-12-15, answered by the owner on 2026-12-16 ("The store paid the carrier"): a bill
payment the counter took and passed to the carrier, on which nothing ever came back.
Index §COMMCALC-134. DB-free, stdlib only, runs on bare Python 3.11.

WHAT EACH SECTION DEFENDS
  A  the verdict itself, and the sentence a manager reads.
  B  honest gaps — a day either report could not answer for is EXCLUDED and COUNTED, never compared
     against an absent feed, and an absent settlement report is never called a settlement gap.
  C  EVERY TENANT, against its own declarations: all four declaration shapes, the sentence each
     publishes instead of a zero, that a house preset is NOT a declaration, and that one company's
     declaration cannot leak into another company's read.
  D  RULE TWO, the registry ruling, and that no vocabulary key hides in the thresholds.
  E  the extension to the recon this reads: Leg A is honest like its siblings, and every existing
     caller is byte-identical.
  L  THE LOCK (design fix): "can this company's records answer this at all" has ONE home, both
     detectors dereference it, no detector re-derives a feed, and a detector that declares shapes is
     wired into the area notes. Fails the build if any of that un-wires.
"""
import ast
import inspect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import billpay_settlement_gap as bsg   # noqa: E402
from app.modules.commcalc import flag_answerability as ans        # noqa: E402
from app.modules.commcalc import flag_registry as reg             # noqa: E402
from app.modules.commcalc import metric_recon as mr               # noqa: E402
from app.modules.commcalc import residual_gap as rg               # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "app", "modules")
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f"   <- {detail!r}"))


def read(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def code_identifiers(src):
    """Every identifier the module's EXECUTABLE source spells — names, attributes, functions,
    arguments and imports — read with `ast`.

    Why not a text scan: a lock about what the code READS must not be tripped by a docstring that
    correctly NAMES the declaration's one home, and must not be satisfied by hiding a real read
    inside a string. `ast` sees neither comments nor string contents, so both halves hold, and it
    reads no string TOKENS at all (which is what `harness_*` rule C3 requires of a harness).
    """
    names = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.alias):
            names.add(node.asname or node.name)
    return names


def row(store, day, sales, processor):
    """A row shaped exactly as `reconcile_billpay_three_way_days` returns one."""
    d = None if (sales is None or processor is None) else round(sales - processor, 2)
    return {"store": store, "day": day, "declared": None, "sales": sales,
            "processor": processor, "delta_sales_processor": d,
            "status": "mismatch" if d else "ok", "gaps": ["no_declared_data"]}


P = {"min_unsettled_amt": 25.0, "min_store_days": 1}
KW = dict(period="November 2026", period_month=11, period_year=2026)


print("\nA. THE VERDICT — A REMITTANCE THE SETTLEMENT REPORT HAS NO RECORD OF")
f, s = bsg.assess([row("S1", "2026-11-02", 400.0, 150.0)], shape=bsg.DECLARED, params=P, **KW)
check("A1 a store whose remittances outrun the settlement report raises one finding", len(f) == 1, f)
check("A2 the finding is the registered type at the store-period grain",
      f[0]["flag_type"] == bsg.V_NOT_SETTLED
      and reg.TYPES[bsg.V_NOT_SETTLED]["grain"] == "store_period", f[0]["flag_type"])
check("A3 the amount is the measured difference, carried as triage size", f[0]["amount"] == 250.0,
      f[0]["amount"])
check("A4 the finding names BOTH sides and the day it is made from",
      "$400.00" in f[0]["description"] and "$150.00" in f[0]["description"]
      and "2026-11-02" in f[0]["description"], f[0]["description"])
check("A5 it states that a bill payment earns no activation commission",
      "no activation commission" in f[0]["description"])
check("A6 it carries no phone number, device or subscriber — a remittance has none",
      f[0]["mdn"] == "" and f[0]["imei"] == "" and f[0]["subscriber_id"] == "")
check("A7 the coaching note says it is not the rep's doing",
      f[0]["coaching_note"].startswith("Nothing the rep did"))
check("A8 the summary adds up to the finding", s["remitted"] == 400.0 and s["settled"] == 150.0
      and s["unsettled"] == 250.0 and s["by_verdict"][bsg.V_NOT_SETTLED] == 1, s)

f, s = bsg.assess([row("S1", "2026-11-02", 400.0, 380.0)], shape=bsg.DECLARED, params=P, **KW)
check("A9 a difference below the threshold in force is counted, not accused",
      not f and s["stores_below_threshold"] == 1, s)

f, s = bsg.assess([row("S1", "2026-11-02", 100.0, 400.0)], shape=bsg.DECLARED, params=P, **KW)
check("A10 the settlement report carrying MORE is a different question and is named, not dressed up",
      not f and s["stores_settled_above_remitted"] == 1, s)

many = [row("S1", "2026-11-%02d" % d, 100.0, 90.0) for d in range(1, 6)]
f, s = bsg.assess(many, shape=bsg.DECLARED, params=P, **KW)
check("A11 a difference too small on any one day still adds up over the period",
      len(f) == 1 and f[0]["amount"] == 50.0, f)
check("A12 the sentence spans the days it is made from",
      "between 2026-11-01 and 2026-11-05" in f[0]["description"], f[0]["description"])

f, _ = bsg.assess([row("S1", "2026-11-01", 400.0, 150.0), row("S2", "2026-11-01", 90.0, 20.0)],
                  shape=bsg.DECLARED, params=P, **KW)
check("A13 one finding per store, in store order",
      [x["store_address"] for x in f] == ["S1", "S2"], f)
check("A14 no store_code is invented here — the one home resolves it",
      all(x["store_code"] is None for x in f))


print("\nB. HONEST GAPS — A DAY NEITHER REPORT ANSWERED FOR IS NOT A FINDING")
f, s = bsg.assess([row("S1", "2026-11-01", 400.0, None), row("S1", "2026-11-02", None, 10.0)],
                  shape=bsg.DECLARED, params=P, **KW)
check("B1 a day one side could not answer for is excluded and COUNTED",
      not f and s["store_days_unanswerable"] == 2 and s["store_days_compared"] == 0, s)
f, s = bsg.assess([row("S1", "2026-11-01", 400.0, None), row("S1", "2026-11-02", 300.0, 100.0)],
                  shape=bsg.DECLARED, params=P, **KW)
check("B2 the answered days are still compared, and only they are",
      len(f) == 1 and f[0]["amount"] == 200.0 and s["store_days_unanswerable"] == 1, (f, s))
check("B3 the unanswered day is not folded into the sentence's day count",
      "over 1 day" in f[0]["description"], f[0]["description"])
f, _ = bsg.assess([], shape=bsg.DECLARED, params=P, **KW)
check("B4 no rows at all raises nothing", not f)
f, _ = bsg.assess([None, "not a row", {}], shape=bsg.DECLARED, params=P, **KW)
check("B5 a malformed row is skipped rather than crashing the sweep", not f)
check("B6 the delta is READ from the recon, never recomputed — the two cannot disagree",
      bsg.fold_by_store([{"store": "S", "day": "2026-11-01", "sales": 10.0, "processor": 1.0,
                          "delta_sales_processor": 7.0}])["S"]["unsettled"] == 7.0)


print("\nC. EVERY TENANT, AGAINST ITS OWN DECLARATIONS (owner directive 2026-10-30)")
SHAPES = {
    bsg.DECLARED: dict(bucket_declared=True, applicable=True, settlement_feed="a_feed"),
    bsg.NOT_APPLICABLE: dict(bucket_declared=True, applicable=False, settlement_feed="a_feed"),
    bsg.NO_BUCKET: dict(bucket_declared=False, applicable=None, settlement_feed="a_feed"),
    bsg.NO_FEED: dict(bucket_declared=True, applicable=True, settlement_feed=None),
}
for want, kwargs in SHAPES.items():
    check(f"C1 {want} is reachable from a company's own declarations",
          bsg.declaration_shape(**kwargs) == want, bsg.declaration_shape(**kwargs))
check("C2 a company that says it does not take bill payments is answered FIRST",
      bsg.declaration_shape(bucket_declared=False, applicable=False,
                            settlement_feed=None) == bsg.NOT_APPLICABLE)
hot = [row("S1", "2026-11-01", 4000.0, 0.0)]
for shape in (bsg.NOT_APPLICABLE, bsg.NO_BUCKET, bsg.NO_FEED, "a_shape_nobody_declared"):
    f, s = bsg.assess(hot, shape=shape, params=P, **KW)
    check(f"C3 {shape} raises NOTHING even on a glaring difference", not f, f)
    check(f"C4 {shape} publishes a SENTENCE instead of a zero",
          len(s["note"]) > 40 and s["answers"] is False, s["note"])
f, s = bsg.assess(hot, shape=bsg.DECLARED, params=P, **KW)
check("C5 a company that HAS declared both gets its answer", len(f) == 1 and s["note"] == "")
check("C6 nothing declared and nothing found are different sentences",
      bsg.unanswerable_note(bsg.NO_BUCKET) != bsg.unanswerable_note(bsg.NOT_APPLICABLE)
      != bsg.unanswerable_note(bsg.NO_FEED))
check("C7 a missing settlement report is called a DATA gap, not a settlement gap",
      "data gap" in bsg.unanswerable_note(bsg.NO_FEED))
check("C8 an unknown shape is not treated as able to answer",
      bsg.shape_answers("whatever") is False
      and bsg.unanswerable_note("whatever") == ans.UNKNOWN_NOTE)
# ★ THE LEAK TEST. A caller that has not asked THIS org must not be able to answer at all: `shape`
# is keyword-only with NO default, so there is no house word behind it to fall back to, and
# `declaration_shape` requires every one of its three arguments.
sig = inspect.signature(bsg.assess)
check("C9 `shape` is REQUIRED — a caller that has not asked the org cannot answer",
      sig.parameters["shape"].default is inspect.Parameter.empty
      and sig.parameters["shape"].kind is inspect.Parameter.KEYWORD_ONLY)
dsig = inspect.signature(bsg.declaration_shape)
check("C10 every declaration argument is required and keyword-only",
      all(p.default is inspect.Parameter.empty and p.kind is inspect.Parameter.KEYWORD_ONLY
          for p in dsig.parameters.values()) and len(dsig.parameters) == 3)
try:
    bsg.assess(hot, params=P, **KW)
    check("C11 calling without the org's declaration is impossible", False, "it was allowed")
except TypeError:
    check("C11 calling without the org's declaration is impossible", True)
# Two companies in one process: each answer is a pure function of its OWN shape, so there is no
# resolved state for a second read to inherit.
a_f, _ = bsg.assess(hot, shape=bsg.DECLARED, params=P, **KW)
b_f, b_s = bsg.assess(hot, shape=bsg.NO_BUCKET, params=P, **KW)
c_f, _ = bsg.assess(hot, shape=bsg.DECLARED, params=P, **KW)
check("C12 one company's declaration never leaks into another company's read",
      len(a_f) == 1 and not b_f and len(c_f) == 1 and b_s["note"], (a_f, b_f, c_f))


print("\nD. RULE TWO, THE RULING, AND NO VOCABULARY HIDING IN A THRESHOLD")
src = read(os.path.join(APP, "commcalc", "billpay_settlement_gap.py"))
check("D1 the type is registered with a ruling on the owner's wording",
      reg.TYPES[bsg.V_NOT_SETTLED].get("commission_discrepancy") is True
      and bsg.V_NOT_SETTLED in reg.COMMISSION_DISCREPANCY)
check("D2 the label reads as a commission discrepancy and says what the finding IS",
      reg.label_of(bsg.V_NOT_SETTLED).startswith(reg.COMMISSION_DISCREPANCY_PREFIX)
      and "settled" in reg.label_of(bsg.V_NOT_SETTLED), reg.label_of(bsg.V_NOT_SETTLED))
check("D3 the registry names the writer and the area a reviewer works",
      reg.TYPES[bsg.V_NOT_SETTLED]["writer"].endswith("billpay_settlement_gap.py")
      and reg.TYPES[bsg.V_NOT_SETTLED]["area"] == "commission")
params = reg.DEFAULT_PARAMS[bsg.V_NOT_SETTLED]
check("D4 the thresholds are POLICY only — no vocabulary key may live here",
      set(params) == {"min_unsettled_amt", "min_store_days"}, params)
check("D5 and no threshold value is a word", all(isinstance(v, (int, float))
                                                 for v in params.values()), params)
check("D6 the detector writes no amount basis, rate, schedule or paid/earned column",
      not re.search(r"\b(rate|basis|schedule|paid_amount|earned)\s*[\"']?\s*[:=]", src))
# A declaration must never carry a person's name (OWNER DIRECTIVE 2026-12-09) and never a tenant's.
check("D7 no owner attribution by name anywhere in the mechanism",
      "owner" in src.lower() and not re.search(r"owner'?s? (?:name|ruling) by", src))
for text in [m["label"] for m in bsg.DECLARATION_SHAPES.values()] + \
            [m.get("reason", "") for m in bsg.DECLARATION_SHAPES.values()]:
    check("D8 a published sentence names no table or column (index §19.38)",
          not re.search(r"\b(exec_metric_config|raw_\w+|commcalc\.\w+|org_id)\b", text), text[:60])


print("\nE. THE RECON THIS READS GAINED AN HONEST LEG A, AND NOTHING ELSE CHANGED")
sales = {("S", "2026-11-01"): {"amount": 100.0}}
proc = {("S", "2026-11-01"): {"amount": 60.0}}
decl = {("S", "2026-11-01"): 99.0}
r_old, s_old = mr.reconcile_billpay_three_way_days(decl, sales, proc)
r_pin, s_pin = mr.reconcile_billpay_three_way_days(decl, sales, proc, declared_present=True)
check("E1 every existing caller (a populated declared map) is byte-identical",
      r_old == r_pin and s_old == s_pin)
check("E2 ...and its declared leg is still a number", r_old[0]["declared"] == 99.0)
r_new, s_new = mr.reconcile_billpay_three_way_days({}, sales, proc, declared_present=False)
check("E3 an absent declared leg is None, not a fake $0.00",
      r_new[0]["declared"] is None and s_new["declared"] is None, r_new[0])
check("E4 ...and it says so in the row's gaps", "no_declared_data" in r_new[0]["gaps"])
check("E5 the B-vs-C pair is still compared on its own",
      r_new[0]["delta_sales_processor"] == 40.0 and r_new[0]["status"] == "mismatch")
check("E6 no delta is invented against the absent leg",
      r_new[0]["delta_declared_sales"] is None and r_new[0]["delta_declared_processor"] is None)
r_one, _ = mr.reconcile_billpay_three_way_days({}, sales, {}, declared_present=False,
                                               processor_present=False)
check("E7 one leg alone is 'one_leg_only' — there is no pair, so it is not a mismatch",
      r_one[0]["status"] == "one_leg_only", r_one[0]["status"])
r_do, _ = mr.reconcile_billpay_three_way_days(decl, {}, {}, sales_present=False,
                                              processor_present=False)
check("E8 ...and 'declared_only' still means what it always meant",
      r_do[0]["status"] == "declared_only", r_do[0]["status"])
check("E9 the detector consumes the recon's own row keys",
      all(k in r_new[0] for k in bsg.RECON_ROW_KEYS), bsg.RECON_ROW_KEYS)


print("\nL. THE LOCK — ONE HOME FOR 'CAN THIS COMPANY ANSWER AT ALL', WIRED TO ITS CALLERS")
ANSWERABILITY_CALLERS = {
    # declaring module → the area-note provider in `watchdog_router` that publishes its sentence.
    "residual_gap": "_residual_gap_note",
    "billpay_settlement_gap": "_billpay_settlement_note",
}
declaring = set()
for fn in sorted(os.listdir(os.path.join(APP, "commcalc"))):
    if not fn.endswith(".py"):
        continue
    body = read(os.path.join(APP, "commcalc", fn))
    if re.search(r"flag_answerability\s+as\s+_?\w+", body) and re.search(r"\.declare\(", body):
        declaring.add(fn[:-3])
check("L1 the scan finds the declaring detectors (it is not matching nothing)",
      declaring == set(ANSWERABILITY_CALLERS), declaring ^ set(ANSWERABILITY_CALLERS))
wd = read(os.path.join(APP, "commcalc", "watchdog_router.py"))
notes = re.search(r"_AREA_NOTES\s*=\s*\{(.*?)\}", wd, re.S)
check("L2 the area-note table is a table of providers, found", bool(notes))
for mod, provider in ANSWERABILITY_CALLERS.items():
    check(f"L3 {mod}'s sentence is wired into the area notes",
          bool(notes) and provider in notes.group(1), notes.group(1) if notes else "")
    body = read(os.path.join(APP, "commcalc", mod + ".py"))
    check(f"L4 {mod} dereferences the one home rather than its own ladder",
          "_answerability.answers(" in body and "_answerability.note(" in body
          and "_answerability.declare(" in body)
    check(f"L5 {mod} holds NO private copy of the answerability ladder",
          not re.search(r'\.get\(\s*["\']answers["\']\s*\)', body), mod)
check("L6 the area note publishes EVERY provider's sentence, not the first",
      "for fn in _AREA_NOTES.get(" in wd and 'join(out)' in wd)
# THE SECOND HALF OF THE DESIGN FIX: this detector derives nothing. It reads the recon that already
# existed, and the sweep hands it the legs from the readers that recon already uses.
ids = code_identifiers(src)
FORBIDDEN_READS = {"client", "table", "schema", "get_supabase", "execute", "rpc"}
check("L7 the detector touches no database and no feed",
      not (ids & FORBIDDEN_READS), sorted(ids & FORBIDDEN_READS))
FORBIDDEN_FEEDS = {"_sales_cell_agg", "exec_metric_config", "_exec_metric_config",
                   "reconcile_billpay_three_way_days", "billpay_processor_feed"}
check("L8 ...and names no feed, classifier or derivation of its own in executable code",
      not (ids & FORBIDDEN_FEEDS) and not {n for n in ids if n.startswith("raw_")},
      sorted((ids & FORBIDDEN_FEEDS) | {n for n in ids if n.startswith("raw_")}))
check("L8b the scan is NOT vacuous — it read the real module",
      {"assess", "fold_by_store", "declaration_shape"} <= ids and len(ids) > 40, len(ids))
check("L9 the sweep builds both legs from the recon's OWN readers",
      "_sales_billpay_for_days" in wd and "_pos_billpay_for_days" in wd
      and "reconcile_billpay_three_way_days" in wd)
check("L10 ...and resolves the settlement report from the registry, not a literal",
      "billpay_processor_feed" in wd)
check("L11 the shared home refuses a shape that cannot answer and cannot say why",
      isinstance(ans.UNKNOWN_NOTE, str) and len(ans.UNKNOWN_NOTE) > 40)
try:
    ans.declare({"x": {"answers": False, "label": "a shape"}})
    check("L12 a silent shape fails at import time", False, "it was accepted")
except ValueError:
    check("L12 a silent shape fails at import time", True)
check("L13 the residual detector's own behaviour is unchanged by the refactor",
      rg.shape_answers(rg.PER_NUMBER) is True and rg.shape_answers(rg.ORDER_LINKED) is False
      and rg.unanswerable_note(rg.PER_NUMBER) == ""
      and "cannot be answered" in rg.unanswerable_note(rg.ORDER_LINKED))


print("\nCONTROL — every rule above can go RED")
check("control: the threshold really suppresses a real finding",
      not bsg.assess([row("S", "2026-11-01", 400.0, 150.0)], shape=bsg.DECLARED,
                     params={"min_unsettled_amt": 10000.0}, **KW)[0])
check("control: a shape that cannot answer would be caught answering",
      bsg.shape_answers(bsg.NO_BUCKET) is False)
check("control: the L1 scan would notice a third declaring detector",
      bool(re.search(r"flag_answerability\s+as\s+_?\w+",
                     "from app.modules.commcalc import flag_answerability as _a")))
check("control: the identifier scan really sees a forbidden read",
      "client" in code_identifiers("def f(client):\n    return client.table('x')\n"))
check("control: ...and does NOT see one that exists only in a docstring",
      "client" not in code_identifiers('"""a client reads the table here."""\nX = 1\n'))
check("control: the L5 pattern really matches a private ladder",
      bool(re.search(r'\.get\(\s*["\']answers["\']\s*\)', 'SHAPES.get(k).get("answers")')))
check("control: the honest Leg A really is a change (a fake zero would read 0.0)",
      mr.reconcile_billpay_three_way_days({}, sales, proc,
                                          declared_present=False)[0][0]["declared"] is None)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    print("FAILED: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
