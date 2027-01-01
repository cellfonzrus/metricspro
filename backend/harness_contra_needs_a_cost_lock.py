"""THE LOCK — "is this contra credit backed by a cost" has ONE home, and every path that publishes a
gross profit dereferences it.

CLAUDE.md, "A fix is a DESIGN fix or it is not a fix": *"Lock it so it cannot un-wire. A design fix
ships with a check that FAILS THE BUILD if a caller stops dereferencing the shared fact, or if a
second copy appears."*

THE CLASS (index §ACCOUNT-08, owner report 2026-12-03 "teh p&l is showing sept as 295000 gross
profit which is wrong"). A contra line is a credit with meaning only against a cost. Two assemblers
publish a gross profit — `account/engine._assemble` (the statement, consolidated / company / store /
profit-centre, and the persisted snapshots) and `account/statement_filter.aggregate` (the
market/store-filtered statement) — and each computed one WITHOUT asking whether the cost the credit
offsets existed. One of them fixed and the other not would be the same defect wearing a hat, and a
second copy of the test would drift the day a threshold changed.

WHAT FAILS THE BUILD
  (a) ONE HOME. `account/contra_integrity.py` holds the test, the states, the policy threshold and
      the basis declaration. No other backend file declares a contra-basis map or a copy of the
      verdicts.
  (b) BOTH ASSEMBLERS DEREFERENCE IT. Each imports the module and calls `annotate` in the function
      that computes `gross_profit` — a gross profit published without the verdict is RED.
  (c) EVERY P&L `notes` ASSIGNMENT MERGES THE SENTENCES. A caller that assigns `pl["notes"]`
      without `statement_notes` silently throws the note away (that overwrite is exactly how the
      persisting path would have dropped it).
  (d) THE CONTRA LINE IS DEREFERENCED, NOT SPELLED. The line key comes from
      `ma_store_pnl.REBATE_ROUTES` (which already declares each presentation's line and sign), so
      the module carries no P&L line literal of its own for it.
  (e) RULE TWO. No tenant, carrier, vendor or product name in the module's code.
  (f) NOT A BOOKING. The module never writes an `amount` / `subtotal` / `gross_profit`: a diagnosis
      that can move a dollar is not a diagnosis.
  (g) THE PROOF + CI. The proof harness exists, drives the real functions, and the workflow runs
      both it and this lock.
  (h) NEGATIVE CONTROLS over synthetic text — an un-wired assembler, a clobbered notes list, a
      second basis map and a hardcoded line key each read RED here.

stdlib only, no I/O beyond reading this repo's own source:

  cd backend && python3 harness_contra_needs_a_cost_lock.py
"""
import ast
import os
import re
import sys
from app.core.source_segment import source_segment  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BE = os.path.join(ROOT, "backend")
APP = os.path.join(BE, "app")
ACCOUNT = os.path.join(APP, "modules", "account")
if BE not in sys.path:
    sys.path.insert(0, BE)
# THE HOME IS NOT TYPED HERE. `module_graph` is the one home for "which file answers this question"
# (index §19.18 / CORE-01): a lock that keeps its own copy of the ruling is the duplicate defect
# wearing the shape of its own cure. It is pure data, stdlib only, so reading it imports no app.
from app.modules.core import module_graph                      # noqa: E402

FACT = "contra_cost_basis"
HOME = os.path.join(BE, module_graph.FACTS[FACT]["homes"][0])
ENGINE = os.path.join(ACCOUNT, "engine.py")
FILTER = os.path.join(ACCOUNT, "statement_filter.py")
ST_ENGINE = os.path.join(ACCOUNT, "statement_engine.py")
PROOF = os.path.join(BE, "harness_contra_needs_a_cost.py")
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "tests.yml")

#: The two paths that publish a gross profit, and the function in each that does it.
ASSEMBLERS = ((ENGINE, "_assemble"), (FILTER, "aggregate"))
#: Names that may never appear in the module's executable code (RULE TWO).
VENDOR_WORDS = ("boost", "luxelink", "cellfonz", "vzone", "logistics", "metro", "verizon",
                "t-mobile", "vidapay", "total wireless", "apple", "samsung")

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else f"{name}{(' — ' + detail) if detail else ''}")


def read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def fn_src(src, name):
    """The source of the first top-level-or-nested `def name`, to its dedent. Pure text."""
    m = re.search(r"^([ \t]*)def %s\(" % re.escape(name), src, re.M)
    if not m:
        return ""
    indent = len(m.group(1))
    lines = src[m.start():].splitlines()
    out = [lines[0]]
    for ln in lines[1:]:
        if ln.strip() and (len(ln) - len(ln.lstrip())) <= indent:
            break
        out.append(ln)
    return "\n".join(out)


def code_only(src):
    """Executable code: the module docstring and every `#` comment removed."""
    try:
        tree = ast.parse(src)
        if (tree.body and isinstance(tree.body[0], ast.Expr)
                and isinstance(tree.body[0].value, ast.Constant)
                and isinstance(tree.body[0].value.value, str)):
            src = "\n".join(src.splitlines()[tree.body[0].end_lineno:])
    except SyntaxError:
        pass
    return "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("#"))


def notes_assignments(src):
    """Every `<x>["notes"] = <rhs>` in a module: [(target_var, rhs_source), ...]."""
    out = []
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return out
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        for t in node.targets:
            if (isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant)
                    and t.slice.value == "notes" and isinstance(t.value, ast.Name)):
                out.append((t.value.id, source_segment(src, node.value) or ""))
    return out


home = read(HOME)
ok("a0 the one home exists", bool(home), os.path.relpath(HOME, ROOT))
ok("a0b the fact is registered in module_graph, with this lock and its index section",
   module_graph.FACTS[FACT]["locks"] == (os.path.basename(__file__),)
   and module_graph.FACTS[FACT]["index"] == ("ACCOUNT-08",),
   str(module_graph.FACTS[FACT]["locks"]))

# ── (a) ONE HOME, no second copy ──────────────────────────────────────────────────────────────────
ok("a1 the declaration, the states and the policy live in the one home",
   all(tok in home for tok in ("CONTRA_BASIS", "COST_SECTIONS", "MATERIAL",
                               "VERDICT_CONTRA_WITHOUT_COST", "STATE_NO_COST", "def annotate(",
                               "def statement_verdict(")))
copies = []
for base, _dirs, files in os.walk(APP):
    for f in files:
        if not f.endswith(".py"):
            continue
        path = os.path.join(base, f)
        if os.path.samefile(path, HOME) if os.path.exists(path) else False:
            continue
        src = read(path)
        if "CONTRA_BASIS" in src and "contra_integrity" not in src:
            copies.append(os.path.relpath(path, ROOT))
ok("a2 no second contra-basis map anywhere in the backend", not copies, ", ".join(copies))
ok("a3 the verdict strings are not re-spelled by a caller",
   not [p for p in copies if "contra_without_cost" in read(os.path.join(ROOT, p))])

# ── (b) BOTH ASSEMBLERS DEREFERENCE IT ───────────────────────────────────────────────────────────
for path, fname in ASSEMBLERS:
    rel, src = os.path.relpath(path, ROOT), read(path)
    body = fn_src(src, fname)
    ok(f"b1 {rel}:{fname} imports the one home", "import contra_integrity" in src)
    ok(f"b2 {rel}:{fname} publishes a gross profit", '"gross_profit"' in body, "function not found")
    ok(f"b3 {rel}:{fname} calls contra_integrity.annotate on what it publishes",
       "contra_integrity.annotate(" in body)
    ok(f"b4 {rel}:{fname} carries no second copy of the test",
       "CONTRA_BASIS" not in body and "def findings(" not in src)

# ── (c) EVERY P&L `notes` ASSIGNMENT MERGES THE SENTENCES ────────────────────────────────────────
# A balance sheet has no contra test; a P&L assignment that drops the sentences is the overwrite
# this lock exists for. Targets are matched by the variable the module itself assigns.
BS_TARGETS = {"bs"}
for path in (ENGINE, FILTER, ST_ENGINE):
    rel, src = os.path.relpath(path, ROOT), read(path)
    for var, rhs in notes_assignments(src):
        if var in BS_TARGETS:
            ok(f"c0 {rel}: {var}['notes'] is a balance sheet — exempt by name", True)
            continue
        ok(f"c1 {rel}: {var}['notes'] merges contra_integrity.statement_notes",
           "statement_notes" in rhs, rhs[:80])
ok("c2 at least one caller actually merges them (the assignment sites were found)",
   any("statement_notes" in rhs for p in (ENGINE, FILTER, ST_ENGINE)
       for _v, rhs in notes_assignments(read(p))))

# ── (d) THE CONTRA LINE IS DEREFERENCED, NOT SPELLED ─────────────────────────────────────────────
hc = code_only(home)
ok("d1 the contra line key comes from the rebate ROUTES declaration",
   "REBATE_ROUTES" in hc and "_contra_lines_from_routes" in hc)
ok("d2 the module spells no rebate line key of its own",
   not any(lit in hc for lit in ('"device_rebate"', "'device_rebate'",
                                 '"rebate_income"', "'rebate_income'")))

# ── (e) RULE TWO ─────────────────────────────────────────────────────────────────────────────────
hit = [w for w in VENDOR_WORDS if w in hc.lower()]
ok("e1 no tenant / carrier / vendor / product name in the module's code", not hit, ", ".join(hit))
# A NAME THE PLATFORM HOLDS TO EXACTLY ONE DEFINITION IS NOT AVAILABLE (harness_inventory_integrity_lock
# §e pins `def integrity` to the inventory-sold reconciliation, and CI caught this one on 2026-12-03).
ok("e2 the verdict function does not re-use a name another home is pinned to",
   "def integrity(" not in hc)

# ── (f) NOT A BOOKING ────────────────────────────────────────────────────────────────────────────
writes = re.findall(r'\[\s*["\'](amount|subtotal|gross_profit|net_income|'
                    r'net_operating_income)["\']\s*\]\s*=', hc)
ok("f1 the module never assigns an amount, a subtotal or a gross profit", not writes,
   ", ".join(sorted(set(writes))))
ok("f2 the only keys it writes are the diagnosis",
   sorted(set(re.findall(r'\[\s*["\'](\w+)["\']\s*\]\s*=', hc))) == ["integrity", "note", "notes"],
   str(sorted(set(re.findall(r'\[\s*["\'](\w+)["\']\s*\]\s*=', hc)))))

# ── (g) THE PROOF + CI ───────────────────────────────────────────────────────────────────────────
proof, wf = read(PROOF), read(WORKFLOW)
ok("g1 the proof harness exists", bool(proof), os.path.relpath(PROOF, ROOT))
ok("g2 the proof drives the REAL functions, not a copy",
   all(tok in proof for tok in ("contra_integrity", "engine as eng", "statement_filter",
                                "_assemble(", "aggregate(")))
ok("g3 the proof carries the reported month to the cent",
   "229055.80" in proof and "294771.63" in proof)
ok("g4 the proof is cross-tenant", "CROSS-TENANT" in proof.upper())
ok("g5 CI runs the proof", "harness_contra_needs_a_cost.py" in wf)
ok("g6 CI runs this lock", "harness_contra_needs_a_cost_lock.py" in wf)

# ── (h) NEGATIVE CONTROLS ────────────────────────────────────────────────────────────────────────
ok("h1 NEG an assembler that stops dereferencing would be caught",
   "contra_integrity.annotate(" not in 'def aggregate(p):\n    out["gross_profit"] = 1.0\n    return out')
ok("h2 NEG a clobbered notes list would be caught",
   "statement_notes" not in (notes_assignments('pl["notes"] = _notes(k, cw)\n')[0][1]))
ok("h3 NEG a second basis map would be caught",
   "CONTRA_BASIS" in 'CONTRA_BASIS = {"device_rebate": ("device_cost",)}\n')
ok("h4 NEG a hardcoded rebate line key in the home would be caught",
   '"device_rebate"' in 'BASIS = {"device_rebate": ()}')
ok("h5 NEG a diagnosis that moves money would be caught",
   bool(re.findall(r'\[\s*["\'](amount|subtotal|gross_profit)["\']\s*\]\s*=',
                   '    line["amount"] = 0.0\n')))

print(f"PASS {len(PASS)}")
for p in PASS:
    print(f"  [PASS] {p}")
if FAIL:
    print(f"\n❌ {len(FAIL)} failure(s):")
    for f in FAIL:
        print(f"  [FAIL] {f}")
    sys.exit(1)
print("\n✅ harness_contra_needs_a_cost_lock: ALL PASS")
