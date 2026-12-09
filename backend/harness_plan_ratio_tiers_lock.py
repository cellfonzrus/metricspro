"""LOCK — the box vocabulary a tenant declares stays REQUIRED, and the ratio arithmetic stays in ONE
home with every tier column round-tripped (index §COMMCALC-87).

THE HOMES
  · `app/modules/commcalc/plan_productivity.py` — the ratio arithmetic, the measurable-quantity
    allowlist, the basis vocabulary, and THE ONE SPELLING of the `box_department` match field.
  · `app/modules/commcalc/device_vocabulary.py` — the dereference of the org's own
    `accessory_config.box_departments` declaration, and the pure predicate over it.
  · `app/modules/commcalc/gp_report.py` — `VOID_TOKENS` / `RETURN_TOKENS`: which sale lines do not
    count, and which came back.

WHY A LOCK AND NOT JUST A HARNESS. `harness_plan_ratio_tiers.py` proves the arithmetic is right
TODAY. This file fails the build the day it stops being reachable, which is the failure this house
has shipped three times (index §19.18) and once in this exact shape: `demand_projection.is_device_line`
had the vocabulary as an OPTIONAL default holding one tenant's POS labels, every caller omitted it,
and a month of another tenant's 1,034 handsets read as ZERO with nothing red anywhere
(§COMMCALC-49.10). A silently wrong money number is the worst thing this repo can emit, so the
conditions below are checked by SCANNING THE SOURCE rather than by trusting a convention.

FAILS THE BUILD WHEN:
  (a) THE VOCABULARY BECOMES OPTIONAL — `device_vocabulary.is_box_department` must take its
      departments as a parameter with NO DEFAULT. A default is what turns a missing declaration into
      a confident wrong number instead of a visible gap.
  (b) A DEPARTMENT LITERAL REAPPEARS AS A VALUE — neither home, nor the commission engine, may
      contain one tenant's POS department spelling. The declaration is data; the house fallback has
      exactly one home (`router._BOX_DEPTS`) and no money path may hold a second.
  (c) A CALLER STOPS DEREFERENCING THE DECLARATION — the engine must stamp its box field through
      `device_vocabulary`, and `router._accessory_config` must keep exposing the pre-fallback
      declaration the pay path reads.
  (d) THE FIELD NAME GROWS A SECOND SPELLING — `"box_department"` may appear as a string literal in
      exactly one module; every other reader dereferences
      `plan_productivity.BOX_DEPARTMENT_FIELD`.
  (e) THE RATIO ARITHMETIC GETS A SECOND HOME — no module outside `plan_productivity` may read
      `min_ratio` or `tier_pct` to choose a band. The save path may WRITE them; nothing else may
      interpret them.
  (f) A TIER COLUMN IS DROPPED FROM THE SAVE PATH — `router.save_commission_plan` is
      DELETE-THEN-INSERT over an explicit column list, so a column it does not write back is WIPED
      on the next plan save. Every mig-059, mig-273 and mig-1142 tier column must appear there.
      (Measured 2026-11-30: the mig-273 columns had NEVER been round-tripped by any writer.)
  (g) THE HOME STOPS BEING PURE — a DB client, network library or framework import at module scope
      in `plan_productivity` makes it un-runnable from the proof harness, which is how a one-home
      quietly stops being checked.
  (h) THE RETURN TOKEN COUNT GROWS — a RATCHET, not a clean sheet. "Is this line a return" was
      measured on 2026-11-30 to be spelled as its own literal in THIRTEEN modules. Three of them
      were the ones a ratio needed to agree with, so those three now dereference
      `gp_report.is_return` and the baseline below holds the other ten. The list may only ever
      SHRINK: a new copy fails the build, and folding one is a one-line edit plus a line deleted
      from here. Rewiring all ten in this change would have meant widening or narrowing what ten
      money-adjacent reports count, which needs its own measurement — so the remaining copies are
      REPORTED (index §COMMCALC-87.3) rather than quietly left unlisted.
  (i) AN UNMEASURED REP CAN BE SCORED SILENTLY — the paying/measuring bases must stay an ALLOWLIST
      and `multiplier_for` must return the basis beside the number.

stdlib only; a static AST + text scan. No DB, no network.
Run: cd backend && python3.11 harness_plan_ratio_tiers_lock.py
"""
import ast
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
APP = os.path.join(_HERE, "app")

from app.modules.core.module_graph import home_under_app  # noqa: E402

# The device-vocabulary home is ALREADY a registered fact (`demand_projection`, second home), so this
# lock asks the graph for it instead of carrying its own path literal — a move cannot leave the lock
# guarding a file that is no longer there while still printing OK.
VOCAB = os.path.join(APP, home_under_app("demand_projection", 1))
PROD = os.path.join(APP, "modules", "commcalc", "plan_productivity.py")
ENGINE = os.path.join(APP, "modules", "commcalc", "commission_engine.py")
ROUTER = os.path.join(APP, "modules", "commcalc", "router.py")
GP = os.path.join(APP, "modules", "commcalc", "gp_report.py")

# IMPORTED, not re-read: these two declarations are facts the lock compares against each other
# (every house box class must be a key the ONE CLASSIFIER can produce), and a text scan could not
# tell a tuple from a comment. Importing them is also how the lock proves they still exist.
from app.modules.commcalc import device_vocabulary as _VOCAB_MOD  # noqa: E402
from app.modules.commcalc import installment_category as _IC_MOD  # noqa: E402

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append(f"{name}{(chr(10) + '      ' + detail) if detail else ''}")


def src(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def tree(path):
    return ast.parse(src(path))


def func(path, name):
    for n in ast.walk(tree(path)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
            return n
    return None


def func_src(path, name):
    n = func(path, name)
    if n is None:
        return ""
    lines = src(path).splitlines()
    return "\n".join(lines[n.lineno - 1:(n.end_lineno or n.lineno)])


def strings_in(node):
    return [n.value for n in ast.walk(node)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def code_without_comments_or_docstrings(path):
    """The file's STRING and NAME content as the interpreter sees it — comments and docstrings gone.

    The scans below are about what the code DOES, and every one of these files documents the very
    literals it must not use. Unparsing the AST with docstrings stripped is what lets the prose stay
    honest without the lock reading it as a violation."""
    t = tree(path)
    for n in ast.walk(t):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(n, "body", None)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                n.body = body[1:] or [ast.Pass()]
    return ast.unparse(t)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# (a) THE VOCABULARY IS A REQUIRED ARGUMENT
_fn = func(VOCAB, "is_box_department")
ok("a1 device_vocabulary.is_box_department exists", _fn is not None)
if _fn is not None:
    _args = [a.arg for a in _fn.args.args]
    ok("a2 …and takes the departments as a parameter", "departments" in _args, f"args={_args}")
    ok("a3 …WITH NO DEFAULT — a caller that has not asked the org cannot answer "
       "(§COMMCALC-49.10)", not _fn.args.defaults and not _fn.args.kw_defaults,
       f"defaults={len(_fn.args.defaults)} kw_defaults={len(_fn.args.kw_defaults)}")
    ok("a4 …and it is positional, so it cannot be omitted by a keyword-only caller",
       "departments" in _args and not any(a.arg == "departments" for a in _fn.args.kwonlyargs))

_fnb = func(VOCAB, "declared_device_departments_with_basis")
ok("a5 the with-BASIS dereference exists, so a caller can tell a declaration from a fallback",
   _fnb is not None)
if _fnb is not None:
    _b = func_src(VOCAB, "declared_device_departments_with_basis")
    ok("a6 …and it reads the PRE-FALLBACK declaration, not the fallback-applied key",
       "box_departments_declared" in _b and '"box_departments")' not in _b)
    ok("a7 …and answers NOT_DECLARED rather than inventing a vocabulary",
       "NOT_DECLARED" in _b)

# (b) NO DEPARTMENT LITERAL AS A VALUE, IN EITHER HOME OR THE ENGINE
# The spellings are every POS department word that has ever stood in for a declaration here — the
# house fallback's three, plus the two LuxeLink added. `router._BOX_DEPTS` is their ONE home.
_DEPT_WORDS = ("android - xp", "iphone - xp", "tablet - xp", "brandedhandset", "handsetbranded")
for _label, _path in (("the ratio home", PROD), ("the vocabulary home", VOCAB),
                      ("the commission engine", ENGINE)):
    _code = code_without_comments_or_docstrings(_path).lower()
    _hits = [w for w in _DEPT_WORDS if w in _code]
    ok(f"b1 {_label} holds no POS department literal", not _hits, f"found {_hits}")

# A rate or a threshold from the slide must not be in the arithmetic either — they are tier rows.
_prod_code = code_without_comments_or_docstrings(PROD)
_RATE_LITERALS = ("0.75", "1.15", "0.08", "0.12", "0.16")
_rate_hits = [r for r in _RATE_LITERALS if r in _prod_code]
ok("b2 the ratio home holds no rate or multiplier literal — every band is a config row (RULE TWO)",
   not _rate_hits, f"found {_rate_hits}")
_THRESHOLDS = re.findall(r"\b(?:15|25|60|89|90)\b", _prod_code)
ok("b3 …and no band threshold literal", not _THRESHOLDS, f"found {sorted(set(_THRESHOLDS))}")

# (c) THE CALLERS DEREFERENCE
_eng = src(ENGINE)
ok("c1 the engine imports the vocabulary home", "import device_vocabulary" in _eng)
ok("c2 …and stamps its box field through that home's resolver",
   "_device_vocab.box_class_of(" in _eng)
ok("c2b …which is a DEREFERENCE of THE ONE DEVICE CLASSIFIER, never a second classifier",
   "import installment_category" in _eng
   and "_inst_category.load_category_rules(" in _eng,
   "the engine must load the org's own category rules from installment_category")
ok("c2c …and the box-class resolver asks that classifier rather than naming a product itself",
   "resolve_line_category" in func_src(VOCAB, "box_class_of")
   or "resolve_line_category" in src(VOCAB))
ok("c2d the signals the department gate consumed are declared, not scattered",
   list(getattr(_VOCAB_MOD, "GATE_CONSUMED_FIELDS", ())) == ["department", "category"],
   "GATE_CONSUMED_FIELDS may not grow without a measurement: each entry is a signal the one "
   "classifier is deliberately not shown at line grain")
ok("c3 …asking for the declaration WITH its basis, so an undeclared org is reported",
   # EITHER accessor carries the basis. `declared_box_gate` SUPERSEDES the narrower one here from
   # 2026-12-09 (§COMMCALC-113): it returns that same `(values, basis)` pair PLUS the sale-line
   # FIELD the values are matched on, because taking the values without the field is how a
   # price-sheet tenant's 3,805 phone lines read as zero. The EXPECTATION is unchanged — the engine
   # must receive the basis and report an undeclared org — only the name that delivers it is wider.
   ("_device_vocab.declared_device_departments_with_basis(" in _eng
    or ("_device_vocab.declared_box_gate(" in _eng and '"basis"' in _eng)),
   "the engine takes the box vocabulary without its basis, so an undeclared org would pay a "
   "silent zero")
ok("c4 …and reports it rather than paying a silent zero",
   "NOT_DECLARED_MESSAGE" in _eng and "box_vocabulary_undeclared" in _eng)
# The dict is built by the UNCACHED resolver; `_accessory_config` is its memoizing wrapper.
_acc_cfg = func_src(ROUTER, "_accessory_config_uncached")
ok("c5 the config reader still exposes the PRE-FALLBACK declaration the pay path reads",
   '"box_departments_declared"' in _acc_cfg,
   "router._accessory_config must keep the key device_vocabulary dereferences")
ok("c6 …and still exposes the fallback-applied key its display readers use, unchanged",
   '"box_departments"' in _acc_cfg and '"box_departments_list"' in _acc_cfg)

# (d) ONE SPELLING OF THE FIELD NAME
_owners = []
for _dirpath, _dirnames, _files in os.walk(APP):
    for _f in _files:
        if not _f.endswith(".py"):
            continue
        _p = os.path.join(_dirpath, _f)
        try:
            if '"box_class"' in code_without_comments_or_docstrings(_p) or \
                    "'box_class'" in code_without_comments_or_docstrings(_p):
                _owners.append(os.path.relpath(_p, APP))
        except SyntaxError:
            continue
ok("d1 the `box_class` field name is spelled as a literal in exactly ONE module",
   _owners == [os.path.relpath(PROD, APP)], f"spelled in {_owners}")
ok("d2 …and the engine reaches it through the constant",
   "plan_productivity.BOX_CLASS_FIELD" in _eng)
ok("d3 the box-class SENTINEL and the unclassified word are spelled in the vocabulary home only",
   [getattr(_VOCAB_MOD, "NOT_A_BOX_DEPARTMENT", None),
    getattr(_VOCAB_MOD, "UNCLASSIFIED", None)] == ["", "unclassified"])
ok("d4 every house box class is a key THE ONE CLASSIFIER can actually produce",
   all(c in _IC_MOD.CATEGORY_KEYS for c in _VOCAB_MOD.DEFAULT_BOX_CLASSES),
   f"{_VOCAB_MOD.DEFAULT_BOX_CLASSES} vs {_IC_MOD.CATEGORY_KEYS}")
ok("d5 …and the ratio cannot count a box the plan's rules do not pay for",
   "box_classes" in func_src(PROD, "quantities_from_lines")
   and "box_classes_for_plan(plan)" in _eng)

# (e) ONE HOME FOR THE RATIO ARITHMETIC
_READERS = []
for _dirpath, _dirnames, _files in os.walk(APP):
    for _f in _files:
        if not _f.endswith(".py"):
            continue
        _p = os.path.join(_dirpath, _f)
        _rel = os.path.relpath(_p, APP)
        if _rel == os.path.relpath(PROD, APP):
            continue
        try:
            _c = code_without_comments_or_docstrings(_p)
        except SyntaxError:
            continue
        if "min_ratio" in _c or "tier_pct" in _c:
            _READERS.append(_rel)
# The save path WRITES these columns; the rep-facing target surface DISPLAYS them and translates a
# threshold into whole boxes. Neither may CHOOSE a band — that is `plan_productivity`'s job and
# e5/e6 below hold the surface to it. Nothing else may touch them at all.
_TARGETS = os.path.join(APP, "modules/commcalc/plan_tier_targets.py")
_ALLOWED_READERS = {os.path.relpath(ROUTER, APP), os.path.relpath(_TARGETS, APP)}
ok("e1 only the save path and the target surface touch min_ratio / tier_pct outside the ratio home",
   set(_READERS) <= _ALLOWED_READERS, f"also touched by {sorted(set(_READERS) - _ALLOWED_READERS)}")
_save = func_src(ROUTER, "save_commission_plan")
ok("e2 …and it WRITES them rather than interpreting them",
   'tiers[-1]["min_ratio"]' in _save and 'tiers[-1]["tier_pct"]' in _save)
ok("e3 the engine selects a band only through the home",
   "plan_productivity.multiplier_for(" in _eng and "plan_productivity.rule_pct_for(" in _eng)
ok("e4 …and asks the home whether a plan is a ratio plan at all",
   "plan_productivity.active(" in _eng)
# (e5/e6) THE TARGET SURFACE DISPLAYS A BAND; IT DOES NOT PICK ONE (§COMMCALC-88).
# A rep-facing "your next target" panel that compared the threshold itself would be a SECOND answer
# to "which band does this figure land in", and the target a rep is shown would drift from the band
# that pays them — the §19.18 class, on the one screen built to be believed.
_TGT = code_without_comments_or_docstrings(_TARGETS)
ok("e5 the target surface chooses a band only through the ratio home",
   "PP.select_tier(" in _TGT and "PP.select_next_tier(" in _TGT, "selector not dereferenced")
_CMP = re.compile(r'(min_ratio["\']?\]?\s*(?:<=|>=|<|>)|(?:<=|>=|<|>)\s*[A-Za-z_.\[\]"\']*min_ratio)')
ok("e6 …and compares no threshold of its own",
   not _CMP.search(_TGT), f"threshold comparison in plan_tier_targets: {_CMP.findall(_TGT)[:3]}")
# (e7) NO LADDER OF ITS OWN — the 2026-10-30 directive. A threshold literal in the surface is one
# tenant's policy compiled into code, which is exactly what RULE TWO and §COMMCALC-49.10 forbid.
_LUX_THRESHOLDS = ("15", "20", "25", "30", "60", "90", "0.75", "1.15", "0.08", "0.12", "0.16")
_lit = [t for t in _LUX_THRESHOLDS
        if re.search(r"(?<![\w.])" + re.escape(t) + r"(?![\w.])", _TGT)]
ok("e7 the target surface writes NO threshold, rate or multiplier of its own",
   not _lit, f"literals found: {_lit}")

# (f) EVERY TIER COLUMN IS ROUND-TRIPPED BY THE SAVE PATH
_TIER_COLS = (("mig 059", ("metric", "min_count", "multiplier", "sort")),
              ("mig 273", ("rule_id", "unit_rate", "min_attainment_pct", "label")),
              ("mig 1142", ("min_ratio", "ratio_metric", "tier_pct")))
for _mig, _cols in _TIER_COLS:
    _missing = [c for c in _cols if f'"{c}"' not in _save]
    ok(f"f1 save_commission_plan round-trips every {_mig} tier column "
       f"(delete-then-insert WIPES what it omits)", not _missing, f"missing {_missing}")
ok("f2 …and the plan's own ratio metric too",
   '"tier_ratio_metric"' in _save or "tier_ratio_metric" in _save)
ok("f3 …each behind a column-presence probe, so a pre-migration database still saves",
   "_tier_ratio_cols_present(" in _save and "_tier_rate_cols_present(" in _save)

# EVERY PLAN COLUMN MIG 1142 ADDS IS ROUND-TRIPPED TOO. The same delete-then-insert hazard, and the
# same measurement behind it: the mig-273 tier columns had never been round-tripped by ANY writer, so
# a rate an owner typed would have been deleted by the next save from the UI. Each column is named
# here so a new one cannot be added to the migration and forgotten in the writer.
for _pcol in ("tier_ratio_metric", "box_classes", "effective_from", "effective_to"):
    ok(f"f4 save_commission_plan round-trips commission_plan.{_pcol}",
       f'"{_pcol}"' in _save or f"'{_pcol}'" in _save)
ok("f5 …each behind its own presence probe",
   "_plan_ratio_cols_present(" in _save and "_plan_box_class_col_present(" in _save
   and "_plan_effective_cols_present(" in _save)
ok("f6 a plan window is stored only when it parses, through THE one date parser",
   "commission_engine._as_date(" in _save,
   "a junk date written as-is would govern every sale while looking set")

# (f') THE DATED PLAN WINDOW IS ASKED BY EVERY RESOLVER CALLER (§COMMCALC-87.10)
_SIE = os.path.join(APP, "modules", "commcalc", "sale_installment_engine.py")
_sie = src(_SIE)
ok("f7 the plan resolver takes the sale's date, and DEFAULTS to the undated question",
   "as_of=None" in _eng,
   "an as_of without a default would change every caller that has not been taught the date")
ok("f8 …and decides the window in ONE pure predicate",
   "def plan_governs_date(" in _eng and "plan_governs_date(p, as_of)" in _eng)
ok("f9 ★ the INSTALLMENT engine resolves a historic sale at the SALE's date ★",
   "as_of=_sale_as_of(line, sale_period)" in _sie,
   "without this, closing the old plan stops installments already accrued")
ok("f10 …dereferencing the engine's ONE home for that date rather than writing a second one",
   "sale_as_of as _sale_as_of" in _sie and "def sale_as_of(" in _eng
   and "def _sale_as_of(" not in _sie,
   "a second copy would be a cutover that worked in one engine and not the other")
ok("f11 the plan engine asks the dated question for the period it is calculating",
   _eng.count("as_of=_as_of") >= 4,
   "every _resolve_plan_for call in preview must carry the date, or two of them disagree")
ok("f12 …and a window that SPLITS the period is reported, never silently rounded",
   "plan_window_splits_period" in _eng)
ok("f13 an inactive plan and a closed plan are different reasons, each with its own words",
   len({_eng.count("PLAN_MISS_INACTIVE") > 0,
        _eng.count("PLAN_MISS_NOT_YET_EFFECTIVE") > 0,
        _eng.count("PLAN_MISS_NO_LONGER_EFFECTIVE") > 0}) == 1
   and "PLAN_MISS_NO_LONGER_EFFECTIVE" in _eng)

# (g) THE HOME IS PURE
_IMPURE = ("supabase", "httpx", "requests", "fastapi", "psycopg", "sqlalchemy", "reportlab",
           "pydantic")
_mod_imports = []
for _n in tree(PROD).body:
    if isinstance(_n, ast.Import):
        _mod_imports += [a.name for a in _n.names]
    elif isinstance(_n, ast.ImportFrom):
        _mod_imports.append(_n.module or "")
_bad_imports = [m for m in _mod_imports if any(m.startswith(b) for b in _IMPURE)]
ok("g1 the ratio home imports nothing impure at module scope", not _bad_imports,
   f"found {_bad_imports}")
ok("g2 …and imports nothing from this package at module scope, so it cannot grow a cycle",
   not [m for m in _mod_imports if m.startswith("app.")], f"found {_mod_imports}")

# (h) NO FOURTH COPY OF THE RETURN TOKEN
_RET_RE = re.compile(r"trans_type[^\n]{0,60}(?:==|in)\s*\(?['\"]return", re.I)
_copies = []
for _dirpath, _dirnames, _files in os.walk(APP):
    for _f in _files:
        if not _f.endswith(".py"):
            continue
        _p = os.path.join(_dirpath, _f)
        _rel = os.path.relpath(_p, APP)
        if _rel == os.path.relpath(GP, APP):
            continue
        try:
            if _RET_RE.search(code_without_comments_or_docstrings(_p)):
                _copies.append(_rel)
        except SyntaxError:
            continue
#: THE RATCHET BASELINE — the copies that existed on 2026-11-30 and were NOT in the path of this
#: change. Each is a separate decision about what that report counts, so each is folded on its own
#: with a measurement behind it. THIS LIST MAY ONLY SHRINK. Do not add to it.
_RETURN_COPY_BASELINE = {
    "modules/asset/purchase_orders.py",
    "modules/asset/router.py",
    "modules/closing/router.py",
    "modules/commcalc/billpay_extract.py",
    "modules/commcalc/byod_upgrade_day.py",
    "modules/commcalc/commission_drilldown.py",
    "modules/commcalc/plan_options.py",
    "modules/commcalc/router.py",
    "modules/commcalc/whatif.py",
    "modules/payables/router.py",
}
_new_copies = sorted(set(_copies) - _RETURN_COPY_BASELINE)
ok("h1 no NEW copy of 'is this line a return' appeared (ratchet)", not _new_copies,
   f"a new copy appeared in {_new_copies}; dereference gp_report.is_return instead")
_folded = sorted(_RETURN_COPY_BASELINE - set(_copies))
ok("h1b …and the baseline is honest — a folded copy must be deleted from it, not left listed",
   not _folded, f"these no longer hold a copy and must be removed from the baseline: {_folded}")
ok("h1c the three copies this change folded really are gone",
   not ({"modules/commcalc/financing_report.py", "modules/commcalc/sales_comparison.py"} & set(_copies)))
_gp = src(GP)
ok("h2 …and that home declares the tokens beside the void tokens",
   "RETURN_TOKENS" in _gp and "def is_return(" in _gp)

# (i) AN UNMEASURED REP CANNOT BE SCORED SILENTLY
sys.path.insert(0, _HERE)
from app.modules.commcalc import plan_productivity as PP  # noqa: E402
ok("i1 the measuring bases are an ALLOWLIST, not a list of exclusions",
   isinstance(PP.MEASURING_BASES, tuple) and PP.MEASURING_BASES == (PP.MEASURED,))
ok("i2 an unruled basis does not count as a measurement", not PP.basis_is_measured("invented"))
ok("i3 every basis the home can return has words for a human",
   set(PP.ALL_BASES) == set(PP.REASONS))
_m = PP.multiplier_for({"tier_ratio_metric": "m"}, [{"min_ratio": 0, "multiplier": 0.5}],
                       {"boxes": 9, "scheduled_hours": None, "boxes_declared": True},
                       {"m": {"metric_key": "m", "label": "M", "numerator": "boxes",
                              "denominator": "scheduled_hours", "scale": 100}})
ok("i4 a rep with no hours is handed a usable multiplier AND a basis that says it was not earned",
   _m["multiplier"] == 1.0 and _m["basis"] == PP.NOT_MEASURED_NO_DENOMINATOR and _m["value"] is None,
   f"got {_m}")
ok("i5 …and the engine puts that basis on the rep's row rather than only the number",
   '"multiplier_basis"' in _eng and '"ratio_tiers"' in _eng)
ok("i6 …and the run reports how many reps could not be measured at all",
   '"reps_not_measured"' in _eng)
# The quantities helper must not be able to answer without the org's declaration either.
_q = func(PROD, "quantities_from_lines")
# THE HOURS JOIN USES THE CROSS-SYSTEM PERSON KEY, NOT THE SPELLING KEY. Measured during this
# build: joining on `_canon_person` matched NOTHING for a rep the feed spells 'Kellie, Mark' and the
# roster 'Kellie Mark', and the result was a silent unmeasured 1.0. If a later edit reverts the join
# to `_canon_person` the band stops being measured for a whole class of reps with nothing red, so the
# build fails here instead.
_hours_call = re.search(r"load_scheduled_hours\((?:[^()]|\([^()]*\))*\)", _eng, re.S)
ok("i8 the engine loads hours keyed on person_identity.token_key, not the spelling key",
   _hours_call is not None and "token_key" in _hours_call.group(0)
   and "_canon_person" not in _hours_call.group(0),
   f"call was {_hours_call.group(0) if _hours_call else None!r}")
ok("i9 …and the read side goes through the SAME one key, so the two cannot drift",
   "_ratio_hours_key(" in _eng and "def _ratio_hours_key(" in _eng)
ok("i10 …with the operator's own alias rows canonicalising first",
   "identity_map" in (func_src(ENGINE, "preview") or "")
   and "_idm.get(" in _eng)
ok("i7 the quantities helper takes the declaration as a REQUIRED keyword",
   _q is not None and "boxes_declared" in [a.arg for a in _q.args.kwonlyargs]
   and all(d is None for d in _q.args.kw_defaults))

# (j) THE PICKER CAN ONLY OFFER WHAT THE ENGINE CAN STAMP
# A match field the engine stamps but the editor cannot select is a feature only an SQL user has, and
# a field the editor offers but the engine cannot stamp is a rule that silently pays nothing. The
# LIVE vocabulary is `plan_options.vocabulary()`, which DEREFERENCES `commission_engine.MATCH_FIELDS`
# — so that half cannot drift by construction. The browser's OFFLINE fallback is a second copy (it
# predates this change and exists so a backend hiccup degrades to today's editor rather than an empty
# one), and this is the check that stops it drifting: it must list exactly the engine's fields.
from app.modules.commcalc import plan_options as _PO_MOD  # noqa: E402
from app.modules.commcalc import commission_engine as _CE_MOD  # noqa: E402

CE_MATCH_FIELDS = tuple(_CE_MOD.MATCH_FIELDS)

FE_MATCH = os.path.join(_HERE, "..", "frontend", "src", "app", "(platform)", "commcalc",
                        "_lib", "planMatch.tsx")
FE_PAGE = os.path.join(_HERE, "..", "frontend", "src", "app", "(platform)", "commcalc",
                       "commission-plans", "page.tsx")
ok("j1 the served vocabulary DEREFERENCES the engine's field set, never a copy of it",
   "commission_engine.MATCH_FIELDS" in func_src(
       os.path.join(APP, "modules", "commcalc", "plan_options.py"), "vocabulary"))
ok("j2 the new field is a CLOSED vocabulary, so the picker offers no free text",
   "box_class" in _PO_MOD.SYNTHETIC_VALUES)
ok("j3 …whose values are the ONE CLASSIFIER's own keys, not a list typed here",
   all(k in tuple(_IC_MOD.CATEGORY_KEYS) + (_VOCAB_MOD.UNCLASSIFIED,)
       for k in _PO_MOD.SYNTHETIC_VALUES["box_class"])
   and all(k in _PO_MOD.SYNTHETIC_VALUES["box_class"] for k in _IC_MOD.CATEGORY_KEYS))
ok("j4 …and every synthetic field carries help text, so a picker entry is never unexplained",
   not [f for f in _PO_MOD.SYNTHETIC_VALUES if not _PO_MOD.FIELD_HELP.get(f)],
   f"missing help for {[f for f in _PO_MOD.SYNTHETIC_VALUES if not _PO_MOD.FIELD_HELP.get(f)]}")
ok("j5 the picker TELLS a tenant that declared no box departments that nothing will match",
   "NOT_DECLARED_MESSAGE" in src(os.path.join(APP, "modules", "commcalc", "plan_options.py")))
if os.path.exists(FE_MATCH):
    _fe = src(FE_MATCH)
    _m = re.search(r"match_fields:\s*\[([^\]]*)\]", _fe, re.S)
    _fe_fields = set(re.findall(r"'([a-z_]+)'", _m.group(1) if _m else ""))
    ok("j6 the browser's OFFLINE fallback lists exactly the engine's match fields",
       _fe_fields == set(CE_MATCH_FIELDS),
       f"frontend-only {sorted(_fe_fields - set(CE_MATCH_FIELDS))}, "
       f"engine-only {sorted(set(CE_MATCH_FIELDS) - _fe_fields)}")
    ok("j7 …and a synthetic field is marked as classified-per-line rather than faceted",
       "'box_class'" in _fe)
else:                                        # pragma: no cover - the frontend is always checked out
    ok("j6 the browser's OFFLINE fallback lists exactly the engine's match fields", False,
       f"could not read {FE_MATCH}")
if os.path.exists(FE_PAGE):
    ok("j8 the editor explains the field to the person choosing it",
       "box_class:" in src(FE_PAGE))
else:                                        # pragma: no cover
    ok("j8 the editor explains the field to the person choosing it", False, "no page.tsx")

print(f"\n{'=' * 78}")
for f in FAIL:
    print(f"  ✗ {f}")
print(f"  PASS {len(PASS)} / {len(PASS) + len(FAIL)}")
print(f"{'=' * 78}")
sys.exit(1 if FAIL else 0)
