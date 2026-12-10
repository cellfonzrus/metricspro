"""THE LOCK — the half that keeps the rep-facing tier target WIRED (index §COMMCALC-88).

Static AST + text scan over the real source. DB-free; runs in CI.

    python3 backend/harness_rep_tier_targets_lock.py

`harness_rep_tier_targets.py` proves the arithmetic is right TODAY. This proves the next change
cannot quietly un-wire it, which is the half this repo has lost three times (§19.18): a registry
written and the callers left reading their own copy.

WHAT IT REFUSES TO LET HAPPEN
  (a) `ladder()` growing a DEFAULT for `tiers` — a caller that has not been handed this plan's own
      rows must not be able to produce a ladder (owner directive 2026-10-30).
  (b) THE SURFACE MEASURING ANYTHING. Boxes, accessory dollars and scheduled hours have one home
      each, in the pay path. The endpoint dereferences `commission_engine.preview`; the moment it
      counts a box or sums an hour of its own, the number a rep is shown can differ from the number
      they are paid on.
  (c) THE ENDPOINT LOSING ITS ORG SCOPE. A tenant-scoped read is where cross-tenant leakage lives,
      and a tier ladder is a tenant's own policy.
  (d) A SECOND COPY of the "which band" or "how many more" arithmetic appearing elsewhere.
  (e) THE MODULE LOSING ITS PURITY — a database read inside it would make the proof harness unable
      to exercise the real rules.
  (f) THE LABEL CHECK GOING UNREAD. A label that lies about its own threshold showed reps a target
      five boxes below the one they were paid on (measured live 2026-12-02), so the surface that
      renders labels must be the surface that reports the disagreement.
"""
import ast
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "app")
TARGETS = os.path.join(APP, "modules/commcalc/plan_tier_targets.py")
ROUTER = os.path.join(APP, "modules/commcalc/router.py")
ENGINE = os.path.join(APP, "modules/commcalc/commission_engine.py")
PROD = os.path.join(APP, "modules/commcalc/plan_productivity.py")

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else f"{name}{(' — ' + detail) if detail else ''}")


def src(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def strip_text(path):
    """Source with comments and docstrings removed, so prose cannot satisfy a check."""
    tree = ast.parse(src(path))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                body[0].value.value = ""
    return ast.unparse(tree)


def func_node(path, name):
    for node in ast.walk(ast.parse(src(path))):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    return None


def func_src(path, name):
    """The function's CODE, docstring removed — prose must never satisfy a check. (The first lock
    draft reported two hour literals that existed only in a docstring warning against them.)"""
    n = func_node(path, name)
    if n is None:
        return ""
    if n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant) \
            and isinstance(n.body[0].value.value, str):
        n.body[0].value.value = ""
    return _q(ast.unparse(n))


def _q(text):
    """Quote-normalised, because `ast.unparse` rewrites \" as ' and a lock must not care."""
    return str(text).replace('"', "'")


TGT = _q(strip_text(TARGETS))
ENDPOINT = func_src(ROUTER, "rep_tier_targets")
HOURROWS = func_src(ROUTER, "_tier_target_hour_rows")

# ── (a) THE VOCABULARY AND THE LADDER STAY REQUIRED ──────────────────────────────────────────────
_lad = func_node(TARGETS, "ladder")
ok("a1 plan_tier_targets.ladder exists", _lad is not None)
if _lad is not None:
    _pos = [a.arg for a in _lad.args.args]
    ok("a2 `tiers` is the FIRST POSITIONAL argument of ladder()",
       _pos[:1] == ["tiers"], str(_pos))
    ok("a3 …and it has NO default, so a caller without the plan's own rows cannot answer",
       len(_lad.args.defaults) == 0, f"{len(_lad.args.defaults)} default(s) on positional args")
    ok("a4 `metric_key` is keyword-only, so a ladder cannot be built by argument order alone",
       "metric_key" in [a.arg for a in _lad.args.kwonlyargs], str(_lad.args.kwonlyargs))
for _fn, _arg in (("units_for_ratio", "scale"), ("more_units_needed", "scale"),
                  ("targets_table", "scale")):
    _n = func_node(TARGETS, _fn)
    ok(f"a5 {_fn}() takes `{_arg}` keyword-only and undefaulted — the metric's OWN scale, never 100",
       _n is not None and _arg in [a.arg for a in _n.args.kwonlyargs]
       and not any(d is not None for d in (_n.args.kw_defaults or [])), _fn)
ok("a6 NO_LADDER is the SAME word the pay path uses, not a second spelling of it",
   "NO_LADDER = PP.NO_RATIO_TIERS" in src(TARGETS))

# ── (b) THE SURFACE MEASURES NOTHING ─────────────────────────────────────────────────────────────
ok("b1 the endpoint dereferences the pay engine for the rep's own figures",
   "commission_engine.preview(" in ENDPOINT, "preview not dereferenced")
ok("b2 …and reads them out of the run's own ratio block",
   "r.get('ratio_tiers')" in ENDPOINT, "per-rep ratio block not read")
# The bare token "storeops" used to stand in for this list. It was a proxy, and on 2026-12-02 it
# refused the RIGHT change: the endpoint must bound a non-self viewer to `storeops.scope_keyset`,
# which is an ACCESS question and measures nothing. Naming the reads the rule actually meant makes
# the check stricter rather than looser — `timelog` and a schema-scoped storeops TABLE read are now
# refused by name — and b3b below pins that the only storeops names left are the two access ones.
_MEASURING = ("daily_sales_feed", "raw_sales", "shifts", "timelog", "scheduled_hours\")",
              'schema("storeops").table', "box_class_of", "quantities_from_lines",
              "load_scheduled_hours")
_leak = [t for t in _MEASURING if t in ENDPOINT]
ok("b3 the endpoint counts no box, reads no shift and sums no hour of its own",
   not _leak, f"measuring call(s) in the endpoint: {_leak}")

# WHAT THE ENDPOINT MAY TAKE FROM STOREOPS: the two ACCESS functions, and nothing else. `scope_keyset`
# answers "whose stores reach this login" and `in_keyset` matches a row against that answer; neither
# counts anything. A third name appearing here is a measurement sneaking in through the access import.
_STOREOPS_OK = {"scope_keyset", "in_keyset"}
_imp = re.findall(r"from app\.modules\.storeops\.router import ([^\n]+)", ENDPOINT)
_storeops_names = {n.strip() for line in _imp for n in line.split(",") if n.strip()}
ok("b3b the only storeops names the endpoint imports are the two ACCESS ones — a span is not a "
   "measurement, and nothing else may ride in on that import",
   _storeops_names <= _STOREOPS_OK, ", ".join(sorted(_storeops_names - _STOREOPS_OK)))
# ★ WALKED TO THE NEW ADDRESS, NOT RELAXED (2026-12-09, §COMMCALC-116) ★
# This was a BARE SUBSTRING COUNT, and it tripped the moment the endpoint read the stored
# `storeops_name` COLUMN off a commcalc table — which is not a storeops read at all. That is the
# same proxy weakness this harness already records a few lines above, in the same shape. The repair
# is to name the two real ways to reach that module and forbid both outside the declared import,
# which is STRICTLY STRONGER than the count it replaces: a `schema("storeops")` read used to be
# caught only by a total that any new column name could unbalance in either direction, so the old
# check could equally have been satisfied by adding a column while sneaking a table read in.
_SO_SCHEMA = re.findall(r"""schema\(\s*["']storeops["']\s*\)""", ENDPOINT)
_SO_MODULE = re.findall(r"app\.modules\.storeops", ENDPOINT)
# every bare `storeops…` token that is NOT the commcalc column `storeops_name`
_SO_TOKENS = [m.group(0) for m in re.finditer(r"storeops(?!_name\b)\w*", ENDPOINT)]
ok("b3c …and the endpoint reaches storeops ONLY through that import — no schema read, and no "
   "other mention of the module than the import itself",
   not _SO_SCHEMA and len(_SO_MODULE) == len(_imp) and len(_SO_TOKENS) == len(_SO_MODULE),
   f"schema reads={_SO_SCHEMA}, module refs={len(_SO_MODULE)}, "
   f"import(s)={len(_imp)}, bare tokens={_SO_TOKENS}")
ok("b4 the target module itself touches no sales or schedule table",
   not any(t in TGT for t in ("daily_sales_feed", "raw_sales", "shifts", "accessory_config")))
ok("b5 the hours table is derived from the reps the run measured, not from a literal list",
   "scheduled_hours" in HOURROWS and "standings" in HOURROWS)
_HOURLITS = [t for t in ("80", "100", "120", "140", "160", "180")
             if re.search(r"(?<![\w.])" + t + r"(?![\w.])", HOURROWS)]
ok("b6 …and contains none of the PDF's own hour rows as literals",
   not _HOURLITS, f"hour literals: {_HOURLITS}")

# ── (c) THE ENDPOINT KEEPS ITS ORG SCOPE ─────────────────────────────────────────────────────────
ok("c1 the endpoint calls require_org before any read",
   "require_org(org_id)" in ENDPOINT, "require_org missing")
_n = func_node(ROUTER, "rep_tier_targets")
_body = (_n.body[1:] if _n is not None and isinstance(_n.body[0], ast.Expr) else
         (_n.body if _n is not None else []))
_first = ast.unparse(_body[0]) if _body else ""
ok("c2 …as its FIRST statement, before the client is even built",
   "require_org" in _first, f"first statement is {_first[:70]!r}")
ok("c3 every config read in the endpoint carries org_id",
   ENDPOINT.count("org_id") >= 6 and "_load_plans(client, org_id)" in ENDPOINT)
ok("c4 the metric vocabulary is read org-scoped through its own home",
   "_plan_prod.load_metrics(client, org_id)" in ENDPOINT)
ok("c5 the response states which org answered, so a mis-scoped read is visible to its caller",
   "'org_id': org_id" in ENDPOINT)
_HARDCODED_ORG = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
ok("c6 no org, plan or tenant uuid is written into the surface or the module",
   not _HARDCODED_ORG.search(TGT) and not _HARDCODED_ORG.search(ENDPOINT + HOURROWS),
   "uuid literal present")

# ── (d) ONE COPY OF THE ARITHMETIC ───────────────────────────────────────────────────────────────
_READERS = []
for _dir, _subdirs, _files in os.walk(APP):
    for _f in _files:
        if not _f.endswith(".py"):
            continue
        _p = os.path.join(_dir, _f)
        if os.path.samefile(_p, TARGETS):
            continue
        try:
            _c = strip_text(_p)
        except (SyntaxError, ValueError):
            continue
        if "units_for_ratio" in _c or "more_units_needed" in _c or "label_disagreements" in _c:
            _READERS.append(os.path.relpath(_p, APP))
ok("d1 the box-target arithmetic has exactly ONE reader, the router surface",
   set(_READERS) <= {os.path.relpath(ROUTER, APP)}, f"also in {sorted(_READERS)}")
ok("d2 and the router reaches it by dereference, never by re-deriving it",
   "_tier_targets.units_for_ratio(" in ENDPOINT and "_tier_targets.more_units_needed(" in ENDPOINT)
_CEIL = [os.path.relpath(os.path.join(d, f), APP)
         for d, _s, fs in os.walk(APP) for f in fs
         if f.endswith(".py") and "boxes_for_next" in src(os.path.join(d, f))]
ok("d3 'boxes for the next tier' is named in at most the two files that own it",
   len(_CEIL) <= 2, f"{_CEIL}")
ok("d4 the module dereferences plan_productivity rather than importing the tier table itself",
   "from app.modules.commcalc import plan_productivity as PP" in src(TARGETS))

# ── (e) THE MODULE STAYS PURE ────────────────────────────────────────────────────────────────────
_IMPURE = ("client", "supabase", "sb()", "execute()", ".table(", ".schema(", "requests", "httpx")
_found = [t for t in _IMPURE if t in TGT]
ok("e1 plan_tier_targets is PURE — no client, no query, no network",
   not _found, f"impure token(s): {_found}")
ok("e2 …so the proof harness can exercise the real rules with no database",
   "harness_rep_tier_targets.py" in src(TARGETS))
ok("e3 it writes nothing into the rows it is given",
   ".append(" in TGT and "tiers[" not in TGT)

# ── (f) THE LABEL CHECK IS READ BY THE SURFACE THAT RENDERS LABELS ───────────────────────────────
ok("f1 the ladder carries the owner's own label, which is why it can lie",
   "'label'" in TGT)
ok("f2 the endpoint asks for the disagreements",
   "_tier_targets.label_disagreements(" in ENDPOINT, "label check not called")
ok("f3 …and puts them on the response",
   "'label_disagreements'" in ENDPOINT)
ok("f4 a disagreement is REPORTED, never rewritten — nothing assigns a label",
   not re.search(r"\[['\"]label['\"]\]\s*=", TGT) and "'label':" in TGT)
ok("f5 the check compares the THRESHOLD, not merely 'any of the row's numbers' — the multiplier in "
   "a stale label is what defeated the looser test",
   "boundary_numbers" in TGT)

# ── (g) THE UNMEASURED ARE NAMED, AND THE WORDS HAVE ONE HOME ────────────────────────────────────
ok("g1 the endpoint builds the manager's roster of unmeasured reps",
   "_tier_targets.unmeasured_roster(" in ENDPOINT)
ok("g2 the roster decides 'measured' through the pay path's ALLOWLIST, not a comparison",
   "PP.basis_is_measured(" in TGT and "basis ==" not in TGT.replace('basis == NO_LADDER', ''))
ok("g3 the reasons shipped to the surface are the pay path's own words",
   "PP.REASONS[" in TGT and "_plan_prod.REASONS" in ENDPOINT)
ok("g4 an unmeasured rep's standing claims no tier",
   "'tier': None" in TGT)

print("\n" + "=" * 78)
for f in FAIL:
    print("  ✗", f)
print(f"  PASS {len(PASS)} / {len(PASS) + len(FAIL)}")
print("=" * 78)
sys.exit(1 if FAIL else 0)
