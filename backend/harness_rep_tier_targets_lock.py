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
  (h) THE COUNT SLIDING BACK OUT OF THE BAND. The employee dashboard and the portal render
      `tier_display.bands`; until 2026-12-14 the COUNT lived on the rep row and the band carried
      ratios only, so one surface told a rep "21 more boxes" and another "14.78 from the top band".
      The arithmetic now has one home inside `_band_display`, the router DEREFERENCES it, and a
      surface that renders a band without printing the count fails this build.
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
# ★ WALKED TO THE NEW ADDRESS, NOT RELAXED (owner directive 2026-12-14) ★
# This used to assert the OPPOSITE — that the endpoint CALLS the two helpers — and that was the
# defect: the count lived in the router, the band display carried only ratios, and the two surfaces
# that render bands (the employee dashboard and the portal) therefore had no count to print while
# `/my/targets`, which reads the rep row, did. The arithmetic now has ONE home inside
# `plan_tier_targets._band_display`, and the router's six fields READ it. So the direction flips:
# the endpoint must NOT compute, and must dereference. Strictly stronger — there is now exactly one
# caller of the helpers in the whole backend, which d1b pins.
ok("d2 ★ the endpoint COMPUTES no count of its own — the arithmetic moved into the one home",
   "units_for_ratio(" not in ENDPOINT and "more_units_needed(" not in ENDPOINT,
   "the router is computing the count a second time")
ok("d2b …and reaches the figures by DEREFERENCING the band `tier_display` composed",
   "tier_display(" in ENDPOINT and "'units_for_next'" in ENDPOINT
   and "'more_units_needed'" in ENDPOINT and "'units_for_top'" in ENDPOINT
   and "'more_units_to_top'" in ENDPOINT, "the six rep-row fields are not dereferenced")
ok("d2c …by the band's OWN rule id, never by the position of a band in the list",
   "rule_id" in ENDPOINT and "_bands_by_rule" in ENDPOINT)
ok("d2d …and the six field NAMES survive, because /my/targets, the exports and commissionExport.ts "
   "read them",
   all(f"'{k}'" in ENDPOINT for k in ("boxes_for_next_tier", "more_boxes_needed",
                                      "boxes_for_top_tier", "more_boxes_to_top",
                                      "target_for_next", "more_needed")))
_CALLERS = [r for r in _READERS
            if "units_for_ratio(" in strip_text(os.path.join(APP, r))
            or "more_units_needed(" in strip_text(os.path.join(APP, r))]
ok("d1b ★ the count arithmetic now has NO caller outside its own module — a second copy appearing "
   "anywhere under app/ fails this build",
   not _CALLERS, f"second copy in {sorted(_CALLERS)}")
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

# ── (h) THE COUNT TRAVELS ON THE BAND, AND EVERY SURFACE THAT RENDERS A BAND PRINTS IT ───────────
# OWNER DIRECTIVE 2026-12-14: *"these targets should be shown in employee dashboards also"*. The
# employee dashboard and the portal render `tier_display.bands`; the rep ROW carried the count and
# the BAND did not, so one surface said "21 more boxes" and the other said "14.78 from the top
# band". This section fails the build if the band loses the count, if a surface renders a band
# without printing it, or if the browser starts composing one.
_bd = func_node(TARGETS, "_band_display")
ok("h1 plan_tier_targets._band_display exists", _bd is not None)
if _bd is not None:
    _kw = [a.arg for a in _bd.args.kwonlyargs]
    _kwd = list(_bd.args.kw_defaults or [])
    ok("h2 it takes the band's OWN `metric` and the rep's `quantities`, keyword-only",
       {"metric", "quantities"} <= set(_kw), str(_kw))
    ok("h3 …and NEITHER has a default: a caller that has not been handed the metric and the rep's "
       "own quantities must not be able to produce a count",
       all(_kwd[_kw.index(k)] is None for k in ("metric", "quantities") if k in _kw),
       str([(k, _kwd[_kw.index(k)] is not None) for k in _kw]))
_BAND_FIELDS = ("unit_kind", "unit_noun", "denominator_kind", "denominator_value",
                "denominator_noun", "units_for_next", "more_units_needed", "units_for_top",
                "more_units_to_top", "count_sentence")
_missing = [k for k in _BAND_FIELDS if f"'{k}'" not in TGT]
ok("h4 the band carries every served count field", not _missing, f"missing {_missing}")
ok("h5 the fields are named NEUTRALLY — a rule ladder counts accessory dollars, and a field called "
   "`boxes_*` on a dollar band is a lie waiting to be printed",
   not re.search(r"'boxes_(?:for|needed|to)\w*':", TGT))
ok("h6 the count is computed through the ONE home, inside the band display",
   "units_for_ratio(" in _q(ast.unparse(_bd)) and "more_units_needed(" in _q(ast.unparse(_bd))
   if _bd is not None else False)
ok("h7 the SENTENCE is composed on the server, so three surfaces cannot tell three stories",
   "def _count_sentence(" in src(TARGETS))
ok("h8 …and the HEADLINE carries it, because the browser composes nothing",
   "count_sentence" in func_src(TARGETS, "tier_display"))
ok("h9 the refusal survives: no figure measured yields no sentence, never a 0",
   "has_figure" in func_src(TARGETS, "_count_sentence"))
# The key→English noun map. These are SCHEMA keys, not a tenant's own vocabulary, so one map is
# right here — but it must COVER the schema, or a sentence is withheld for want of a word.
_NOUNS = re.search(r"UNIT_NOUNS = \{([^}]*)\}", src(TARGETS))
ok("h10 the key→noun map exists and has ONE home", _NOUNS is not None and src(TARGETS).count("UNIT_NOUNS = {") == 1)
if _NOUNS:
    _have = set(re.findall(r'"([a-z_]+)":', _NOUNS.group(1)))
    _prod_src = src(PROD)
    _declared = set()
    for _grp in re.findall(r"RATIO_(?:NUMERATORS|DENOMINATORS) = \(([^)]*)\)", _prod_src):
        _declared |= set(re.findall(r'"([a-z_]+)"', _grp))
    ok("h11 …and it covers every quantity the pay engine can measure, so no count is ever printed "
       "without its noun",
       _declared and _declared <= _have, f"unnamed: {sorted(_declared - _have)}")

# ── THE BROWSER SIDE: a surface that renders a band must print the count ─────────────────────────
FE = os.path.join(os.path.dirname(HERE), "frontend", "src")


def fe(rel):
    with open(os.path.join(FE, rel), encoding="utf-8") as fh:
        return fh.read()


_READER = fe("lib/tierDisplay.ts")
ok("h12 the reader DECLARES the count fields, so a surface can carry them without an `any`",
   all(f"{k}:" in _READER for k in _BAND_FIELDS), "TierBandDisplay is missing count fields")
ok("h13 …and exposes the served sentence through one accessor",
   "export function bandCountSentence(" in _READER)
ok("h14 the browser composes NO count — no ceiling, no division by hours, no subtraction of a total",
   not re.search(r"Math\.ceil", _READER)
   and not re.search(r"units_for_next\s*-", _READER)
   and not re.search(r"more_units_needed\s*=", _READER))
# EVERY surface that renders bands, found by its dereference of the reader rather than by a list a
# new page can be added outside of.
_BAND_SURFACES = []
for _d, _sub, _fs in os.walk(FE):
    for _f in sorted(_fs):
        if not _f.endswith((".ts", ".tsx")):
            continue
        _rel = os.path.relpath(os.path.join(_d, _f), FE).replace(os.sep, "/")
        if _rel == "lib/tierDisplay.ts":
            continue
        if "tierBands(" in fe(_rel):
            _BAND_SURFACES.append(_rel)
ok("h15 at least one surface renders bands, so h16 is not passing vacuously",
   bool(_BAND_SURFACES), "no band-rendering surface found")
_silent = [r for r in _BAND_SURFACES if "bandCountSentence" not in fe(r)]
ok("h16 ★ every surface that renders a band PRINTS THE COUNT — a dashboard showing a rep only a "
   "ratio distance is the defect of 2026-12-14",
   not _silent, f"renders bands without the count: {_silent}")

# ── NEGATIVE CONTROLS for (h) — each check above can go red ──────────────────────────────────────
ok("h17 NEG h5 would catch a `boxes_*` field name coming back",
   bool(re.search(r"'boxes_(?:for|needed|to)\w*':", "x = {'boxes_for_next': 1}")))
ok("h18 NEG h16 would catch a band surface that prints no count",
   "bandCountSentence" not in "const b = tierBands(x)[0]; return <div>{b.to_top_ratio}</div>")
ok("h19 NEG d2 would catch the router computing the count again",
   "units_for_ratio(" in "x = _tier_targets.units_for_ratio(a, b, scale=c)")
ok("h20 NEG d1b tells a CALL apart from a dereference of the same name — a dict key named "
   "`more_units_needed` is the fix, not the defect",
   "more_units_needed(" not in "row['x'] = band.get('more_units_needed')"
   and "more_units_needed(" in "more_units_needed(a, b, c, scale=d)")

print("\n" + "=" * 78)
for f in FAIL:
    print("  ✗", f)
print(f"  PASS {len(PASS)} / {len(PASS) + len(FAIL)}")
print("=" * 78)
sys.exit(1 if FAIL else 0)
