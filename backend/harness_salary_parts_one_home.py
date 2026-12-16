#!/usr/bin/env python3
"""THE LOCK for §STOREOPS-21 — a salary figure names the people in it, through ONE ledger.

OWNER DIRECTIVE 2026-12-16 and the design-fix rule (CLAUDE.md 2026-09-20): a fix ships with a check
that FAILS THE BUILD if a caller stops dereferencing the shared fact, or if a second copy appears.

WHAT COULD UN-WIRE, AND IS CHECKED HERE
───────────────────────────────────────
  A. the ledger stops being pure (a database reaches into the arithmetic the proofs run DB-free);
  B. the producer gains a statement that moves a store's figure WITHOUT recording the part, so the
     drill-down silently explains less than the figure — the single most likely regression, because
     every future pay rule is one more `d["amount"] += …`;
  C. a SECOND per-person labour derivation appears (the sibling defect the index rules forbid);
  D. the drill-down's gate stops being default-closed, or starts reading a reporting SCOPE as a
     permission (§CORE-80 / §CORE-83's class);
  E. the key stops being TICKABLE, which would lock every non-admin out with no way back (§CORE-48);
  F. a surface grows its OWN permission test for the drill instead of the one mirror, which is how
     one screen starts offering a click another refuses;
  G. the declaration of WHICH P&L lines drill becomes a hand-kept literal;
  H. the unpriced-hours fact stops being published, so a figure built partly from hours costed at
     nothing prints as complete again.

Negative controls at the end PROVE the sweep can go red.
DB-free, stdlib only.
"""
import ast
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

#: THE shared comment stripper (`harnesslib`), which strips `//` lines BEFORE `/* */` blocks — the
#: order matters, and getting it wrong swallows whole files ([[comment-strip-order-trap]]).
from harnesslib import js_code_only

_p, _f = 0, 0


def check(name, ok, why=""):
    global _p, _f
    if ok:
        _p += 1
        print(f"  PASS  {name}")
    else:
        _f += 1
        print(f"  FAIL  {name}" + (f" — {why}" if why else ""))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def frontend(rel):
    with open(os.path.join(ROOT, "..", "frontend", rel), encoding="utf-8") as fh:
        return fh.read()


def py_code_only(src):
    """Source with comments and docstrings removed — a check that greps PROSE is answered by its own
    docstring ([[a-lock-that-reads-prose-is-not-a-lock]])."""
    out = []
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return src
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
               and isinstance(body[0].value.value, str):
                docstrings.add((body[0].lineno, body[0].end_lineno))
    skip = set()
    for lo, hi in docstrings:
        skip.update(range(lo, (hi or lo) + 1))
    for i, line in enumerate(src.splitlines(), start=1):
        if i in skip:
            continue
        out.append(re.sub(r"(?<!['\"])#.*$", "", line))
    return "\n".join(out)


print("§STOREOPS-21 — A SALARY FIGURE NAMES THE PEOPLE IN IT")
print("=" * 90)

LP_SRC = read("app/modules/storeops/labour_parts.py")
ROUTER = read("app/modules/storeops/router.py")
ROUTER_CODE = py_code_only(ROUTER)
SALARY = read("app/modules/storeops/payroll_salary.py")
LC = read("app/modules/storeops/labour_cost.py")
ACC = read("app/modules/account/router.py")
ACC_CODE = py_code_only(ACC)
GATES = read("app/modules/account/report_gates.py")
COA = read("app/modules/account/coa.py")
ENGINE = read("app/modules/account/engine.py")
RBAC = frontend("src/lib/rbac.ts")

# ── §A the ledger is pure ────────────────────────────────────────────────────────────────────────
print("\n§A — THE LEDGER IS PURE ARITHMETIC")
_imports = set()
for node in ast.walk(ast.parse(LP_SRC)):
    if isinstance(node, ast.Import):
        _imports.update(a.name for a in node.names)
    elif isinstance(node, ast.ImportFrom):
        _imports.add(node.module or "")
_joined = " ".join(sorted(_imports))
check("A1 no database or web framework is reachable from the ledger",
      not any(t in _joined for t in ("fastapi", "supabase", "app.core.database", "psycopg")),
      f"imports: {_joined}")
check("A2 it dereferences the store-key home instead of re-spelling the sentinel",
      "labour_cost" in LP_SRC and "is_unattributed" in LP_SRC,
      "the 'belongs to no store' test has been copied here")
check("A3 it derives no dollar from a rate",
      "pay_rate" not in py_code_only(LP_SRC).replace('"pay_rate"', "").replace("'pay_rate'", "")
      or "* rate" not in py_code_only(LP_SRC),
      "the ledger has started computing pay rather than recording it")

# ── §B every statement that moves the figure records its part ────────────────────────────────────
print("\n§B — THE FIGURE AND ITS PARTS MOVE TOGETHER")
#: The producer's body alone: from its def to the next top-level def.
_m = re.search(r"\ndef get_payroll_by_store\(.*?(?=\n@router|\ndef get_payroll_by_store_route)",
               ROUTER_CODE, re.S)
BODY = _m.group(0) if _m else ""
check("B0 the producer was found", bool(BODY))
_moves = len(re.findall(r'd\["amount"\]\s*[+-]=|_d_row\["amount"\]\s*[+-]=|'
                        r'by_store\[_store\]\["amount"\]\s*-=', BODY))
_records = len(re.findall(r"_labour_parts\.add\(", BODY))
check("B1 every statement that moves a store's dollars also records the part",
      _moves and _records >= _moves,
      f"{_moves} money statements vs {_records} ledger records — a figure moved with no part behind it")
check("B2 the inactive-employee leg records its parts too",
      "priced=_priced" in BODY and "parts=parts" in BODY,
      "a terminated employee's real hours are in the figure and must be in its parts")
check("B3 the salary override MOVES the parts rather than leaving the hourly dollars behind",
      "parts=parts" in BODY and "replace_amount" in SALARY,
      "apply_to_by_store no longer carries the ledger")
check("B4 the ledger narrows when the rows are narrowed to a caller's keyset",
      "drop_store" in BODY,
      "a caller served fewer stores could read the parts of a store whose row was withheld")
check("B5 the footing verdict is PUBLISHED, not asserted internally",
      "parts_foot" in BODY and "foots(" in BODY,
      "a drill-down that explains less than its figure must SAY so")
check("B6 the per-person money is served only to a caller that asked",
      "with_parts" in BODY and "if with_parts" in BODY,
      "the payroll route's own payload must be unchanged")

# ── §C no second derivation ──────────────────────────────────────────────────────────────────────
print("\n§C — ONE DERIVATION, NOT TWO")
_readers = []
for dirpath, _dirs, files in os.walk(os.path.join(ROOT, "app")):
    for fn in files:
        if not fn.endswith(".py"):
            continue
        rel = os.path.relpath(os.path.join(dirpath, fn), ROOT)
        if rel.endswith("storeops/labour_parts.py"):
            continue
        src = py_code_only(read(rel))
        if re.search(r"rows_for_store|unpriced_summary|employee_parts", src):
            _readers.append(rel)
_ALLOWED_READERS = {
    "app/modules/storeops/router.py",          # the producer: it WRITES the ledger
    "app/modules/storeops/labour_cost.py",     # the door
    "app/modules/account/router.py",           # the one drill-down endpoint
}
check("C1 only the producer, the door and the one endpoint touch the ledger",
      set(_readers) <= _ALLOWED_READERS,
      f"unexpected readers: {sorted(set(_readers) - _ALLOWED_READERS)}")
check("C2 the allowlist is not stale",
      _ALLOWED_READERS <= set(_readers),
      f"allowlisted but no longer a reader: {sorted(_ALLOWED_READERS - set(_readers))}")
check("C3 the endpoint reads the parts through the DOOR, never the producer directly",
      "per_store_parts" in ACC_CODE,
      "account/router has started calling the payroll producer itself")
check("C4 'can this person's hours be priced' has ONE test",
      "has_usable_pay" in SALARY and ACC_CODE.count("has_usable_pay") == 0
      and len(re.findall(r"def has_usable_pay", SALARY)) == 1,
      "a second priceability rule has appeared")

# ── §D the gate ─────────────────────────────────────────────────────────────────────────────────
print("\n§D — DEFAULT-CLOSED, ADMIN-ONLY, AND A SCOPE IS NEVER A GRANT")
check("D1 the drill-down endpoint asks the module's one gate WITH THIS REPORT'S OWN KEY",
      re.search(r"require_finance_access\([^)]*keys=\(report_gates\.SALARY_DRILLDOWN,\)\)",
                ACC_CODE) is not None,
      "it must pass the module gate (§CORE-80's lock) and pass it the narrow key, so holding "
      "`finance_statements` does not open a colleague's pay")
check("D2 the affordance and the refusal resolve through ONE answer",
      "if can_view_salary_drilldown(authorization)" in GATES
      and "can_view_report(authorization, (SALARY_DRILLDOWN,))" in GATES
      and "report_gates.can_view_salary_drilldown" in ACC_CODE,
      "the page's affordance and the server's refusal must land on the same resolution, or they "
      "can disagree about the same person")
check("D3 the gate reads no scope",
      "scope" not in py_code_only(GATES).split("def can_view_salary_drilldown")[-1],
      "a reporting span has started standing in for a permission")
check("D4 it is its own key, not the books' key",
      'SALARY_DRILLDOWN = "salary_drilldown"' in GATES
      and "salary_drilldown" not in str(re.search(r"FINANCE_PAGE_GRANTS = (.*)", GATES).group(1)),
      "holding the books would open every colleague's pay")
try:
    from app.modules.account import report_gates as _rg
    check("D5 a figure grant opens no page",
          set(_rg.FIGURE_GRANTS).isdisjoint(set(_rg.FINANCE_PAGE_GRANTS))
          and set(_rg.FIGURE_GRANTS) | set(_rg.FINANCE_PAGE_GRANTS) == set(_rg.REPORT_LABELS))
    check("D6 neither an administrator-less caller nor a scope passes",
          _rg.grant_allowed(None, _rg.SALARY_DRILLDOWN) is False
          and _rg.grant_allowed({"perms": {"scope": "all"}}, _rg.SALARY_DRILLDOWN) is False
          and _rg.grant_allowed({"role": "admin"}, _rg.SALARY_DRILLDOWN) is True)
except Exception as e:                                     # pragma: no cover - import failure is a red
    check("D5 a figure grant opens no page", False, str(e))
    check("D6 neither an administrator-less caller nor a scope passes", False, str(e))

# ── §E tickable ─────────────────────────────────────────────────────────────────────────────────
print("\n§E — THE KEY CAN BE GRANTED FROM THE ROLES SCREEN")
check("E1 registered in DATA_GRANTS", bool(re.search(r"\{\s*key:\s*'salary_drilldown'", RBAC)),
      "closing a key with no way to grant it locks everyone out for good (§CORE-48)")
check("E2 NOT declared open to a company-wide scope",
      "salary_drilldown" not in (re.search(
          r"SCOPE_OPENS_THESE_GRANTS\s*:\s*string\[\]\s*=\s*\[(.*?)\]", RBAC, re.S) or
          type("x", (), {"group": lambda *_a: ""})()).group(1))
check("E3 NOT in the finance PAGE set (holding the drill must not open the books)",
      "salary_drilldown" not in (re.search(
          r"FINANCE_GRANTS\s*:\s*string\[\]\s*=\s*\[(.*?)\]", RBAC, re.S) or
          type("x", (), {"group": lambda *_a: ""})()).group(1))

# ── §F one affordance for the three surfaces ─────────────────────────────────────────────────────
print("\n§F — ONE AFFORDANCE, THREE SURFACES")
SURFACES = {
    "src/app/(platform)/accounts/pl/page.tsx": "the P&L report",
    "src/app/(platform)/commcalc/gp/page.tsx": "the Gross Profit report",
    "src/app/(platform)/accounts/page.tsx": "the finance hub",
}
for rel, what in SURFACES.items():
    src = frontend(rel)
    check(f"F1 {what} mounts the shared affordance", "SalaryDrillLink" in src)
    check(f"F2 {what} holds no salary permission test of its own",
          "salary_drilldown" not in src,
          "a surface deciding for itself is how one screen offers a click another refuses")
#: CODE ONLY. This component's own comments QUOTE the directive ("it shoulud not give them a message
#: that they are not allowed"), so a check that greps the raw file is answered by the very sentence
#: it is enforcing — the [[a-lock-that-reads-prose-is-not-a-lock]] trap, in the file that explains it.
LINK = js_code_only(frontend("src/components/SalaryDrillLink.tsx"))
#: ★ THE API PREFIX IS THE ADDRESS ★ (§CORE-44, and it bit this component): `api()` prefixes
#: nothing, so a path written without `/api/v1` reaches the Next app, 404s, and the caller's own
#: `catch` presents that 404 as the server's answer — a drill that looks refused rather than
#: misaddressed. Asserted on the SERVED path, in the same code-only text, so a later edit that drops
#: the prefix fails here rather than in the browser. `harness_one_domain_lock` holds the general
#: claim across every frontend call; this one is about THIS endpoint by name.
check("F2b the affordance calls the endpoint at the address the site proxies",
      re.search(r"api\(`/api/v1/account/labour-breakdown\?", LINK) is not None,
      "a path without /api/v1 reaches the Next app and 404s")
check("F3 the affordance is ABSENT, not disabled, for an ungranted reader",
      "if (!offered) return <>{children}</>" in LINK,
      "the directive is that there is nothing to click and no refusal message")
check("F4 it says nothing about being refused",
      not re.search(r"not allowed|no permission|restricted|denied", LINK, re.I),
      "an ungranted reader must not be told they are missing out")
check("F5 it renders the HOUSE drill panel, not a panel of its own",
      "DrillDownPanel" in LINK,
      "a 74th drill shape with its own tie-out")

# ── §G which lines drill is DERIVED and SERVER-SIDE ─────────────────────────────────────────────
print("\n§G — THE SERVER SAYS WHICH FIGURES DRILL")
check("G1 the declaration is derived from the expense routes, never hand-listed",
      "PEOPLE_DRILL_LINES = frozenset(line for line" in COA,
      "a literal list stops covering a labour line added later")
check("G2 the engine stamps the flag from that one declaration",
      "coa.PEOPLE_DRILL_LINES" in py_code_only(ENGINE))
for rel, what in SURFACES.items():
    if "gp/page" in rel:
        continue   # the GP report has a salary COLUMN of its own, not a P&L line
    check(f"G3 {what} reads the server's flag rather than a line key of its own",
          "people_drill" in frontend(rel),
          "a page guessing which key is a salary stops offering the drill when the chart changes")

# ── §H the unpriced fact is published ───────────────────────────────────────────────────────────
print("\n§H — HOURS COSTED AT NOTHING ARE SAID, NOT SMOOTHED")
check("H1 the producer publishes them", "unpriced_summary" in BODY)
check("H2 the door carries them through verbatim", '"unpriced"' in py_code_only(LC))
check("H3 the endpoint narrows them to the figure being drilled", '"unpriced"' in ACC_CODE)
check("H4 the panel states it BEFORE the rows", "unpriced" in LINK
      and LINK.index("unpriced") < LINK.index("DrillDownPanel panel"),
      "a reader who adds the rows up would conclude the figure is complete")
check("H5 no rate is ever invented for them",
      not re.search(r"assum\w* rate|default_rate|AVERAGE_RATE", LP_SRC + ACC_CODE, re.I))

# ── §I the drill is about the figure that was clicked ───────────────────────────────────────────
# §STOREOPS-21.7, owner report 2026-12-16: *"the salary break is giving the break up aof all salries,
# only the break up is required for the store it was clicked for"*. §G taught the surfaces WHICH
# figures drill and left WHAT a figure is a figure OF unsaid, so every narrowed statement asked the
# endpoint about the estate. The subject is not guessable from a line key — the builder that
# narrowed the figure is the only thing that knows it.
print("\n§I — A FIGURE SAYS WHICH STORES IT IS A FIGURE OF")
SF = read("app/modules/account/statement_filter.py")
check("I1 the engine stamps the subject from the SAME set it summed the amount from",
      re.search(r"stores_in_scope is not None:\s*\n\s*row\[.drill_stores.\]\s*=\s*sorted\("
                r"stores_in_scope\)", py_code_only(ENGINE)),
      "a subject derived from anything but the scope can disagree with the figure")
check("I2 consolidated names NO store, because 'every store' is not 'these zero stores'",
      "if stores_in_scope is not None:" in py_code_only(ENGINE))
check("I3 the filtered builder stamps the stores the filter BOUND",
      re.search(r"if drill_stores:\s*\n\s*bucket\[.lines.\]\[key\]\[.drill_stores.\]",
                py_code_only(SF))
      and re.search(r"aggregate\(\s*picked\s*,\s*st_type\s*,\s*structure=structure\s*,\s*"
                    r"drill_stores=matched_addrs\s*\)", py_code_only(SF)),
      "the filtered figure and its drill-down must come from one store set")
check("I4 only a line that drills to people carries a subject at all",
      py_code_only(SF).count("drill_stores") and "PEOPLE_DRILL_LINES" in py_code_only(SF))
check("I5 the endpoint accepts the SET, not one store",
      re.search(r"def labour_breakdown\([^\n]*stores:\s*List\[str\]", ACC_CODE))
check("I6 a blank subject is never widened to the estate",
      re.search(r"if str\(a or \"\"\)\.strip\(\)", ACC_CODE),
      "a page sending an empty value asks about nothing it can name, not about every store")
for rel, what in SURFACES.items():
    check(f"I7 {what} tells the server what its figure is about",
          re.search(r"stores=\{", frontend(rel)),
          "a surface that names no subject is answered for the whole estate")
check("I8 no surface works the subject out from its own filter widgets — the P&L and the hub "
      "quote the server's own answer",
      all("drill_stores" in frontend(rel)
          for rel in SURFACES if "gp/page" not in rel),
      "three surfaces deciding for themselves is three answers to one question")

# ── negative controls ───────────────────────────────────────────────────────────────────────────
print("\n§Z — NEGATIVE CONTROLS (the sweep must be able to go red)")
_fake_body = 'd["amount"] += hrs * rate\n'
check("Z1 §B1 goes red when a money statement has no ledger record behind it",
      not (len(re.findall(r'd\["amount"\]\s*[+-]=', _fake_body))
           <= len(re.findall(r"_labour_parts\.add\(", _fake_body))))
check("Z2 §F3 goes red when the affordance is merely disabled",
      "if (!offered) return <>{children}</>" not in "<button disabled={!offered}>")
check("Z3 §F4 goes red on a refusal message",
      bool(re.search(r"not allowed|no permission|restricted|denied",
                     "you are not allowed to drill", re.I)))
check("Z5 §I5 goes red when the endpoint takes one store only",
      not re.search(r"def labour_breakdown\([^\n]*stores:\s*List\[str\]",
                    'def labour_breakdown(period: str, store: str = "", authorization=""):'))
check("Z6 §I7 goes red on a surface that names no subject",
      not re.search(r"stores=\{", "<SalaryDrillLink period={period} label='Salary'>"))
check("Z4 §E1 goes red when the key is not registered",
      not bool(re.search(r"\{\s*key:\s*'salary_drilldown'", "export const DATA_GRANTS = []")))

print("=" * 90)
print(f"{_p} passed, {_f} failed")
sys.exit(1 if _f else 0)
