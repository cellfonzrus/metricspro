"""DB-FREE PROOF: the bracket rule and grid are DECLARABLE, by administrators, against each
tenant's own vocabulary — and nothing here can invent a column, a default or a second reader
(index §COMMCALC-147).

★ THE DEFECT THIS LOCKS OUT IS A FLOOR NOTHING READS. A band threshold stored against a metric this
organization has no window rule for is a number that LOOKS declared and does nothing: the reader
believes a band is set, no location is ever judged against it, and every screen downstream answers
"no bracket" with no error at all. §E refuses it and names the metrics that are declared, because a
vocabulary an admin cannot see is a ruling they cannot make.

★ AND THE SECOND, WHICH IS THE OWNER'S 2026-10-30 CLASS EXACTLY: AN EDITOR WITH ITS OWN COLUMN LIST.
The metrics a grid row states a floor for are the TENANT's words, and a default behind them would be
one tenant's vocabulary offered to another — the one place in this codebase where a house default is
banned. `bracket_columns` takes both declarations as REQUIRED keyword arguments with nothing behind
them, so a caller that has not asked the org cannot answer, and §D holds the page to it.

★ AND THE THIRD: A WRITER WITH ITS OWN COLUMN LIST. The rate home gained a rung and then a bracket,
and both times the only writer had a hand-typed list that did not (§19.18, five times in this repo).
The field list, the on-conflict target and the columns a lagging schema may lack all have ONE home
in `mr_bracket_store`, and §B fails the build if either endpoint spells one of its own.

★ AND THE FOURTH: A BUTTON AS A SECURITY CONTROL. `may_declare` decides what is RENDERED. §C proves
every write is refused by the API itself for a caller without the grant, so hiding a control is a
courtesy and never the gate.

No client, no network, no clock.
"""
import ast
import inspect
import pathlib
import re

from app.core import data_grant as dg
# â THE ONE HOME for "what source text produced this node". The first draft sliced it with the
# stdlib call directly and `harness_source_segment_one_home` §A2 went red: a file that so much as
# NAMES that call outside the home is a second copy waiting to drift from the three traps the home
# exists for (a form feed, a non-ASCII column, a node with no position information). This helper is
# byte-identical to it, proved so node by node, and imports nothing but `ast` and `re` — so it costs
# this import-free lock nothing.
from app.core.source_segment import source_segment
from app.modules.commcalc import mr_bracket as mrb
from app.modules.commcalc import mr_bracket_store as mrbs

# ★ THE ROUTER AND THE GATE ARE READ AS TEXT, NOT IMPORTED, and that is deliberate. Both pull in
# fastapi, and this lock runs in a CI job that installs nothing — `harness_ci_pipefail_lock` caught
# exactly that and was right to: a harness that dies with ModuleNotFoundError before check one is a
# file, not a gate. Reading the source keeps this DB-free AND import-free, which is what lets it run
# in the cheap job beside the other commission locks. `data_grant` IS imported, because §C has to
# RUN the grant rule rather than read it — a gate asserted from its own source text is a gate
# nobody proved answers False.

P = F = 0


def ck(label, cond):
    global P, F
    if cond:
        P += 1
        print("  ok   %s" % label)
    else:
        F += 1
        print("  FAIL %s" % label)


ROOT = pathlib.Path(__file__).resolve().parent.parent
MIG = ROOT / "database" / "migrations"
PAGE = ROOT / "frontend" / "src" / "app" / "(platform)" / "commcalc" / "mr-bracket-setup" / "page.tsx"

_POLICY_SQL = (MIG / "1184_mr_bracket_policy.sql").read_text(encoding="utf-8")
_GRID_SQL = (MIG / "1185_mr_bracket_grid.sql").read_text(encoding="utf-8")
_PAGE = PAGE.read_text(encoding="utf-8")

_ROUTER_SRC = (ROOT / "backend" / "app" / "modules" / "commcalc" / "router.py").read_text(
    encoding="utf-8")
_GATES_SRC = (ROOT / "backend" / "app" / "modules" / "account" / "report_gates.py").read_text(
    encoding="utf-8")
_ROUTER_TREE = ast.parse(_ROUTER_SRC)
_ROUTER_FNS = {n.name: n for n in ast.walk(_ROUTER_TREE) if isinstance(n, ast.FunctionDef)}


def _fn(name):
    """One function's own source, read off the file — never a character window of it, which cuts
    before the last line and reds a correct check (§COMMCALC-145.5 §E8 was red for that reason)."""
    node = _ROUTER_FNS[name]
    return source_segment(_ROUTER_SRC, node) or ""


_POLICY_EP = _fn("upsert_mr_bracket_policy")
_GRID_EP = _fn("upsert_mr_bracket_grid_row")
_DEL_POLICY = _fn("delete_mr_bracket_policy")
_DEL_GRID = _fn("delete_mr_bracket_grid_row")
_WRITE = _fn("_mrb_write")
_WRITE_GATE = _fn("_mrb_may_declare") + _fn("_mrb_require_declare")
_SCREEN1 = _fn("get_mr_bracket_grid")
_COLUMNS_FN = inspect.getsource(mrb.bracket_columns)

#: The grant key, DEREFERENCED from the declaration it gates rather than spelled here.
_KEY = mrbs.DECLARE_GRANT
#: A finance key, read from that module's own source rather than imported with fastapi behind it.
#: It is the "another key is not this key" control of §C8 — and, in §C3a, the proof that this key is
#: NOT in the finance registry. That check exists because the first draft of this work PUT it there:
#: `harness_finance_read_needs_a_grant` §M20c went red in CI, because `REPORT_LABELS` is the FINANCE
#: grant registry and its keys must partition into the page set the /accounts layout opens on and the
#: figure set that opens no page. A commission key in there is a second meaning for one registry.
_FINANCE_KEY = re.search(r'FINANCE_STATEMENTS = "([a-z_]+)"', _GATES_SRC).group(1)
_RBAC_SRC = (ROOT / "frontend" / "src" / "lib" / "rbac.ts").read_text(encoding="utf-8")


def _columns_of(sql, table):
    """Every column the migration's CREATE TABLE declares, read off the file itself."""
    body = sql.split("create table if not exists commcalc.%s (" % table, 1)[1].split("\n);", 1)[0]
    found = []
    for line in body.split("\n"):
        m = re.match(r"\s*([a-z_]+)\s+[a-z]", line)
        if m:
            found.append(m.group(1))
    return found


_POLICY_COLS = _columns_of(_POLICY_SQL, "mr_bracket_policy")
_GRID_COLS = _columns_of(_GRID_SQL, "mr_bracket_grid")


def _key_of(sql, index_name):
    """The unique index's column tuple, read off the migration."""
    frag = sql.split(index_name, 1)[1].split("(", 1)[1].split(")", 1)[0]
    return [c.strip() for c in frag.split(",")]


print("\n§A  the writable shape is the table's own, and the store's is its one home")
ck("A1 the two field lists exist and are tuples, so a caller cannot append to the shared one",
   isinstance(mrbs.POLICY_WRITABLE_FIELDS, tuple) and isinstance(mrbs.GRID_WRITABLE_FIELDS, tuple))
_NEVER = {"id", "org_id", "created_at", "updated_at"}
ck("A2 neither list offers a column the store owns — accepting an org_id from a payload is how one "
   "tenant writes into another's grid, and a caller-set id or timestamp is a forged record",
   not (_NEVER & set(mrbs.POLICY_WRITABLE_FIELDS)) and not (_NEVER & set(mrbs.GRID_WRITABLE_FIELDS)))
ck("A3 every writable policy field is a real column of migration 1184 %r"
   % ([f for f in mrbs.POLICY_WRITABLE_FIELDS if f not in _POLICY_COLS],),
   all(f in _POLICY_COLS for f in mrbs.POLICY_WRITABLE_FIELDS))
ck("A4 every writable grid field is a real column of migration 1185 %r"
   % ([f for f in mrbs.GRID_WRITABLE_FIELDS if f not in _GRID_COLS],),
   all(f in _GRID_COLS for f in mrbs.GRID_WRITABLE_FIELDS))
ck("A5 every column of 1184 an admin must be able to state IS writable, so a migration cannot add "
   "one the only writer silently drops %r"
   % (sorted(set(_POLICY_COLS) - _NEVER - set(mrbs.POLICY_WRITABLE_FIELDS)),),
   set(_POLICY_COLS) - _NEVER == set(mrbs.POLICY_WRITABLE_FIELDS))
ck("A6 the same for 1185 %r"
   % (sorted(set(_GRID_COLS) - _NEVER - set(mrbs.GRID_WRITABLE_FIELDS)),),
   set(_GRID_COLS) - _NEVER == set(mrbs.GRID_WRITABLE_FIELDS))
ck("A7 the policy on-conflict target IS the unique index migration 1184 creates, not a second "
   "statement of the key that could drift from it",
   mrbs.POLICY_ON_CONFLICT.split(",") == _key_of(_POLICY_SQL, "mr_bracket_policy_key"))
ck("A8 the grid on-conflict target IS the unique index migration 1185 creates",
   mrbs.GRID_ON_CONFLICT.split(",") == _key_of(_GRID_SQL, "mr_bracket_grid_key"))
ck("A9 every key column is one a lagging schema is checked for, so a write that cannot land is "
   "refused rather than shorn of a key column — which would overwrite the row beside it",
   all(c in " ".join(mrbs.SCHEMA_MAY_LAG_COLUMNS) or c in _NEVER
       for c in mrbs.GRID_ON_CONFLICT.split(",")))

print("\n§B  the writer dereferences the one home and types no list of its own")
ck("B1 the policy endpoint builds its row from POLICY_WRITABLE_FIELDS",
   "mrbs.POLICY_WRITABLE_FIELDS" in _POLICY_EP)
ck("B2 the grid endpoint builds its row from GRID_WRITABLE_FIELDS",
   "mrbs.GRID_WRITABLE_FIELDS" in _GRID_EP)
ck("B3 neither endpoint spells an on-conflict column list of its own",
   "org_id,carrier_id" not in _POLICY_EP and "org_id,carrier_id" not in _GRID_EP)
ck("B4 both set org_id from the request's own org and neither reads it from the payload",
   'row["org_id"] = org_id' in _POLICY_EP and 'row["org_id"] = org_id' in _GRID_EP
   and 'payload.get("org_id")' not in _POLICY_EP and 'payload.get("org_id")' not in _GRID_EP)
ck("B5 both call require_org before anything else touches the database",
   _POLICY_EP.index("require_org(org_id)") < _POLICY_EP.index("sb()")
   and _GRID_EP.index("require_org(org_id)") < _GRID_EP.index("sb()"))
ck("B6 every delete is org-scoped, so no tenant can reach another's row by guessing an id",
   '.eq("org_id", org_id)' in _DEL_POLICY and '.eq("org_id", org_id)' in _DEL_GRID)
ck("B7 a write the schema cannot take is refused in WORDS naming the migration, and nothing is "
   "written — never a raw store error nobody can act on",
   "SCHEMA_MAY_LAG_COLUMNS" in _WRITE and "SCHEMA_BEHIND_NOTE" in _WRITE)
ck("B9 the three-value loader is UNPACKED into three names, never bound to one — a pair or a "
   "triple read as one value yields a list whose first element is a list, and the failure surfaces "
   "a line further on and outside any guard (§CLOSING-05, which cost every tenant its metric "
   "catalogue for 24 days). The integration tests caught exactly this here before it shipped.",
   "policies, grid, declared_notice = mrbs.fetch_declarations(" in _GRID_EP)
ck("B10 ... and the schema notice is told apart from 'you have declared no rule', because an admin "
   "acts on the two differently",
   "SCHEMA_BEHIND_NOTE" in _GRID_EP and "NO_POLICY_FIRST_NOTE" in _GRID_EP)
ck("B8 there is exactly ONE upsert helper for both relations, so the degradation cannot be wired "
   "for one table and forgotten for the other",
   _POLICY_EP.count("_mrb_write(") == 1 and _GRID_EP.count("_mrb_write(") == 1
   and ".upsert(" not in _POLICY_EP and ".upsert(" not in _GRID_EP)

print("\n§C  the gate is the API's, and the reads are not gated")
ck("C1 both writes require the grant",
   "_mrb_require_declare(authorization)" in _POLICY_EP
   and "_mrb_require_declare(authorization)" in _GRID_EP)
ck("C2 both deletes require it too — a withdrawal is a change",
   "_mrb_require_declare(authorization)" in _DEL_POLICY
   and "_mrb_require_declare(authorization)" in _DEL_GRID)
ck("C3 the key is TICKABLE in the Roles screen, so an admin can see and grant what they are "
   "granting rather than a bare string — a key closed with no way to grant it locks everyone out "
   "for good (§CORE-48)",
   re.search(r"\{\s*key:\s*'%s'" % re.escape(_KEY), _RBAC_SRC) is not None)
ck("C3a the key is NOT in the FINANCE registry — that registry's own lock partitions its keys into "
   "finance pages and finance figures, and a commission key in it is a second meaning for one "
   "registry (it went red in CI the first time one was put there)",
   ("MR_BRACKET_DECLARE" not in _GATES_SRC) and (_KEY not in _GATES_SRC))
ck("C3b the router DEREFERENCES the key from the declaration's own module, never respelling it",
   "mrbs.DECLARE_GRANT" in _WRITE_GATE and "mrbs.DECLARE_GRANT_LABEL" in _WRITE_GATE
   and ("'%s'" % _KEY) not in _WRITE_GATE and ('"%s"' % _KEY) not in _WRITE_GATE)
ck("C3c the browser's wording is the same wording the refusal serves, so the permission an admin "
   "ticks is spelled the same in both places",
   mrbs.DECLARE_GRANT_LABEL in _RBAC_SRC)
ck("C4 the grant is DEFAULT-CLOSED: a signed-in caller holding no grants does not hold it",
   dg.holds({"role": "employee", "perms": {}}, _KEY) is False)
ck("C5 an unresolved token holds nothing, so the gate degrades CLOSED",
   dg.holds(None, _KEY) is False)
ck("C6 an administrator holds it without anything being granted, which is the owner's "
   "'with admin rights' stated once",
   dg.holds({"role": "admin", "perms": {}}, _KEY) is True)
ck("C7 a role an admin granted the key to holds it, so it really is delegable and not admin-forever",
   dg.holds({"role": "employee", "perms": {"data": {_KEY: True}}},
            _KEY) is True)
ck("C8 holding ANOTHER key is not holding this one",
   dg.holds({"role": "employee", "perms": {"data": {_FINANCE_KEY: True}}},
            _KEY) is False)
ck("C9a both deletes refuse an id the uuid column could not hold BEFORE the store is asked, and "
   "with the SAME refusal a foreign id gets \u2014 a masked 500 is a gate that did not answer, and a "
   "different status for 'malformed' is an oracle for which ids exist (\u00a7CORE-71)",
   all("_stored_id.refuse_if_unstorable(row_id," in src for src in (_DEL_POLICY, _DEL_GRID)))
ck("C9b the shape refusal comes AFTER the grant, so a caller holding nothing cannot use it to learn "
   "anything at all",
   all(src.index("_mrb_require_declare") < src.index("refuse_if_unstorable")
       for src in (_DEL_POLICY, _DEL_GRID)))
ck("C9 the READ is not gated by it — a band threshold is a target a manager must be able to read "
   "to chase, and gating the read would hide the target from the people chasing it",
   "_mrb_require_declare" not in _SCREEN1)

print("\n§D  the columns are the tenant's own words, and there is nothing behind them")
ck("D1 nothing declared means NO columns, so no form can offer a floor against a metric nobody "
   "named — zero columns is the honest answer and an invented one is not",
   mrb.bracket_columns(policies=[], grid=[]) == ())
_P1 = [{"metric_key": "B", "sort_order": 2}, {"metric_key": "A", "sort_order": 1}]
ck("D2 the policies lead IN THEIR DECLARED ORDER, the same order the resolver tries them, so the "
   "editor and the measurement show one sequence and not two",
   mrb.bracket_columns(policies=_P1, grid=[]) == ("A", "B"))
ck("D3 a metric only the grid carries is APPENDED, never dropped — a floor already declared for a "
   "metric the rule no longer names is still a row an admin has to see and correct",
   mrb.bracket_columns(policies=_P1, grid=[{"min_rate": {"C": 0.5}}]) == ("A", "B", "C"))
ck("D4 a metric in both is named once",
   mrb.bracket_columns(policies=_P1, grid=[{"min_rate": {"A": 0.5}}]) == ("A", "B"))
_tried = None
try:
    mrb.bracket_columns([], [])                                       # type: ignore[misc]
except TypeError as exc:
    _tried = str(exc)
ck("D5 both declarations are REQUIRED KEYWORD arguments: a caller that has not asked the org which "
   "metrics it declared cannot answer by accident (owner directive 2026-10-30)",
   _tried is not None)
_TENANT_A = mrb.bracket_columns(policies=[{"metric_key": "ALPHA"}], grid=[])
_TENANT_B = mrb.bracket_columns(policies=[{"metric_key": "BETA"}], grid=[])
ck("D6 one tenant's vocabulary never appears in another's answer",
   _TENANT_A == ("ALPHA",) and _TENANT_B == ("BETA",) and not set(_TENANT_A) & set(_TENANT_B))
ck("D7 the function holds no metric name of its own — every string constant in it is empty or a "
   "key of the row shape, never a word a carrier uses %r"
   % ([n.value for n in ast.walk(ast.parse(_COLUMNS_FN.lstrip()))
       if isinstance(n, ast.Constant) and isinstance(n.value, str)
       and n.value not in {"", "metric_key", "sort_order", "min_rate"}
       and "\n" not in n.value],),
   not [n.value for n in ast.walk(ast.parse(_COLUMNS_FN.lstrip()))
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
        and n.value not in {"", "metric_key", "sort_order", "min_rate"} and "\n" not in n.value])

print("\n§E  the refusals, each naming a different fact")
ck("E1 a floor against an undeclared metric is refused, and the refusal NAMES what is declared",
   "UNDECLARED_METRIC_NOTE" in _GRID_EP and "%s" in mrbs.UNDECLARED_METRIC_NOTE)
ck("E2 the refusal is computed from THIS ORG's declarations, through the one home, not from a list",
   "mrb.bracket_columns(" in _GRID_EP and "mrbs.fetch_declarations(" in _GRID_EP)
ck("E3 a band with no floor at all is refused — a band no reading can fall in is not a band",
   "min_rate is required" in _GRID_EP)
ck("E4 a band before any rule is refused with the sentence that says the rule comes first",
   "NO_POLICY_FIRST_NOTE" in _GRID_EP)
ck("E5 a rule with no metric is refused, in the carrier's own words rather than ours",
   "metric_key is required" in _POLICY_EP)
ck("E6 the two counts that have no house default are REQUIRED, because another tenant's window is "
   "not this one's",
   '"replenishments_required", "lookback_months"' in _POLICY_EP)
ck("E7 both declarations are DATED, so a quarter nobody re-declared is not a quarter with no rule",
   "effective_date is required" in _POLICY_EP and "effective_date is required" in _GRID_EP)
ck("E8 measured_at is checked against the ONE vocabulary, which mirrors migration 1184's own CHECK "
   "so the editor cannot offer a value the database refuses",
   "mrb.MEASURED_AT" in _POLICY_EP
   and all(v in _POLICY_SQL for v in mrb.MEASURED_AT))
ck("E9 counted_until is deliberately NOT checked, and the code says why: 1184 gives it no "
   "constraint and nothing reads it, so a vocabulary invented at the call site would be the only "
   "definition of a rule nobody has made",
   "DELIBERATELY NOT CHECKED" in _POLICY_EP and "mrb.COUNTED_UNTIL" not in _POLICY_EP)

print("\n§F  the page renders every declared column and invents none")
ck("F1 the floor inputs are generated from the server's column list",
   "columns.map(" in _PAGE)
ck("F2 the columns come from the payload's editor block and not from a constant in the page",
   "ed.columns" in _PAGE or "editor.columns" in _PAGE)
_WORDS = re.findall(r"\b\d+MR\b|\bBracket \d\b", _PAGE)
ck("F3 the page spells no metric or band name of its own %r" % (_WORDS,), not _WORDS)
ck("F4 the page reads may_declare and prints the server's own sentence when the caller may not "
   "declare — rather than a blank screen that reads like a broken page",
   "may_declare" in _PAGE and "locked_note" in _PAGE)
ck("F5 with no rule the page prints the server's sentence instead of a band form offering columns "
   "nobody named",
   "no_policy_note" in _PAGE)
ck("F6 the grid on this page is the ONE component every bracket screen renders, never a table of "
   "its own",
   "BracketGrid" in _PAGE)
ck("F7 a floor left empty is NOT sent, so an undeclared metric stays undeclared rather than "
   "becoming a floor of zero — two different claims about a band",
   "if (v !== null) minRate[c] = v" in _PAGE)

print("\n§G  no second reader of one question")
_ROUTES = list(_ROUTER_FNS.values())
_GETS = [f.name for f in _ROUTES
         for d in f.decorator_list
         if isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "get"
         and d.args and isinstance(d.args[0], ast.Constant)
         and "mr-bracket" in str(d.args[0].value) and "setup" in str(d.args[0].value)]
ck("G1 the editor has NO read of its own: a second GET of these two tables is a second answer to "
   "one question, and the day a column is added only one of them would grow %r" % (_GETS,),
   not _GETS)
ck("G2 the page reads through Screen 1's endpoint",
   "/commcalc/mr-bracket-grid'" in _PAGE)
ck("G3 Screen 1's endpoint serves the editor's own shape from the rows it already loaded",
   '"editor"' in _SCREEN1 and "mrb.bracket_columns(" in _SCREEN1)
ck("G4 and it serves the writable field lists from the one home, so the page cannot disagree with "
   "the writer about what a row has",
   "mrbs.POLICY_WRITABLE_FIELDS" in _SCREEN1 and "mrbs.GRID_WRITABLE_FIELDS" in _SCREEN1)

print("\n§I  negative controls — each proves the check above it can go red")
ck("I1 (control) A5 really would see a column left out of the writable list: dropping one from the "
   "policy list makes the sets differ",
   set(_POLICY_COLS) - _NEVER != set(mrbs.POLICY_WRITABLE_FIELDS[1:]))
ck("I2 (control) A7 really compares tuples: a key with one column removed does NOT match",
   mrbs.POLICY_ON_CONFLICT.split(",")[:-1] != _key_of(_POLICY_SQL, "mr_bracket_policy_key"))
ck("I3 (control) C4's grant rule can answer True, so a False there is a refusal and not a "
   "function that refuses everything",
   dg.holds({"role": "employee", "perms": {"modules": [_KEY]}},
            _KEY) is True)
ck("I4 (control) D1's empty answer is not what the function always returns",
   mrb.bracket_columns(policies=[{"metric_key": "X"}], grid=[]) == ("X",))
ck("I5 (control) D7's sweep really finds a planted carrier word — it is run over a string holding "
   "one and sees it",
   [n.value for n in ast.walk(ast.parse('x = "7MR"'))
    if isinstance(n, ast.Constant) and isinstance(n.value, str)
    and n.value not in {"", "metric_key", "sort_order", "min_rate"}])
ck("I6 (control) F3's pattern really matches the shape it hunts",
   re.findall(r"\b\d+MR\b|\bBracket \d\b", "floors for 7MR and Bracket 2"))
ck("I7 (control) G1's walk really can find a GET: it finds Screen 1's on the same tree",
   [f.name for f in _ROUTES for d in f.decorator_list
    if isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "get"
    and d.args and isinstance(d.args[0], ast.Constant)
    and str(d.args[0].value) == "/mr-bracket-grid"])
ck("I9 (control) C3a's sweep really can find a key in the finance registry: the finance key "
   "itself IS in that module's source, so an absence there is a measurement and not a typo",
   (_FINANCE_KEY in _GATES_SRC) and (_KEY != _FINANCE_KEY))
ck("I8 (control) B4's needle is a real line of both endpoints and not a string that happens to be "
   "absent everywhere",
   'row["org_id"] = org_id' in _POLICY_EP + _GRID_EP)

print("\n%d passed, %d failed" % (P, F))
raise SystemExit(1 if F else 0)
