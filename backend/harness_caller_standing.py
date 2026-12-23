#!/usr/bin/env python3
"""LOCK — may a caller the platform could not identify act? (index §CORE-109)

Found by access-probe run 358 (2026-12-23, module `supply`). `asset/purchase_orders
._require_po_admin` answered `if caller is None: return` — it ALLOWED — and it is the gate on the act
that opens a live browser session at a vendor's ordering portal with the tenant's STORED password.

WHAT THIS FAILS THE BUILD FOR:

  §A  the one home is there, is PURE, and its refusal sentences cannot be defaulted
  §B  no SHIPPED caller-predicate permits an unidentified caller without a declared reason,
      and no declaration is stale (both directions — a dead excuse is live permission, §CORE-88)
  §C  no SHIPPED gate returns on an unidentified caller without a declared reason, same both ways
  §D  the gate the probe found DEREFERENCES the one home, and an act that spends a stored
      credential is never declared lenient
  §E  negative controls — a check nobody has watched go red is not a check

WHY THE PREDICATES ARE CALLED AND THE GATES ARE READ. A predicate is pure over the caller, so the
honest question is what it ANSWERS for `None`; a source-text sweep for `if caller is None` would be
satisfied by prose and blinded by a helper (a lock that reads prose is not a lock — paid for three
times). A gate resolves the caller itself against the database, so it cannot be asked without
patching the very thing under test; for those the question goes to the TREE, via `ast`, never a text
search (§CORE-105.6c).
"""
import ast
import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core import caller_standing as cs  # noqa: E402

BACKEND = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(BACKEND, "app")
FAILED = []


def check(label, cond, detail=""):
    if cond:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label}" + (f"\n         {detail}" if detail else ""))
        FAILED.append(label)
    return bool(cond)


# ── §A the one home ───────────────────────────────────────────────────────────────────────────────
print("\n§A  the one home is there and is pure")
SRC = open(os.path.join(APP, "core", "caller_standing.py"), encoding="utf8").read()
check("A1 the three standings are distinct values",
      len({cs.NO_TOKEN, cs.UNKNOWN, cs.RESOLVED}) == 3)
check("A2 no credential at all is its own standing", cs.standing(None, None) == cs.NO_TOKEN)
check("A3 a token naming no row is a DIFFERENT standing", cs.standing("u", None) == cs.UNKNOWN)
check("A4 an EMPTY row is RESOLVED, not unidentified (§CORE-72's may_pick_any({}) lesson)",
      cs.standing("u", {}) == cs.RESOLVED)
sig = inspect.signature(cs.refuse_unknown_caller)
check("A5 both refusal sentences are REQUIRED keywords (§CORE-55)",
      all(sig.parameters[p].default is inspect.Parameter.empty
          and sig.parameters[p].kind is inspect.Parameter.KEYWORD_ONLY
          for p in ("no_token_detail", "unknown_detail")),
      str(sig))
tree = ast.parse(SRC)
top_imports = {n.module or "" for n in tree.body if isinstance(n, ast.ImportFrom)}
check("A6 the home imports no module of the platform at the top level (it is pure)",
      not any(m.startswith("app.") for m in top_imports), sorted(top_imports))
check("A7 the home reads no database",
      "supabase" not in SRC.lower() and ".table(" not in SRC and "sb()" not in SRC)
check("A8 `declared` cannot default on either ratchet",
      all(inspect.signature(f).parameters["declared"].default is inspect.Parameter.empty
          for f in (cs.undeclared_lenient, cs.stale_declarations,
                    cs.undeclared_lenient_gates, cs.stale_gate_declarations)))
check("A9 the tree to read cannot default either",
      inspect.signature(cs.lenient_gates_in_tree).parameters["app_root"].default
      is inspect.Parameter.empty)


# ── §B the shipped predicates ─────────────────────────────────────────────────────────────────────
print("\n§B  every shipped caller-predicate, ASKED")
PREDS = cs.shipped_predicates(APP)
# ANTI-VACUITY BY NAME, never by a count (§CORE-82.5 / harness_subject_set_lock §B1): a number can be
# padded and tells you nothing about WHICH subject left. These two ship today and are the walk's
# positive controls — one lenient, one strict — so a walk that has stopped seeing predicates fails
# here rather than passing B1 and B2 silently.
WALK_CONTROLS = {
    "app.modules.asset.invoice_due.invoice_due_allowed",       # answers True for an unidentified caller
    "app.modules.core.control_box.ai_guard_decision",          # answers {"allow": False} for one
}
check("B0 the walk still sees its named positive controls (anti-vacuity)",
      WALK_CONTROLS <= set(PREDS), str(sorted(WALK_CONTROLS - set(PREDS))))
check("B0b ★ the EXACT set of predicates that permit an unidentified caller ★ — a predicate that "
      "joins or leaves it names itself here",
      {n for n, f in PREDS.items() if cs.permits_unidentified(f) is True}
      == set(cs.LENIENT_BY_DESIGN),
      str(sorted({n for n, f in PREDS.items() if cs.permits_unidentified(f) is True}
                 ^ set(cs.LENIENT_BY_DESIGN))))
check("B1 none permits an unidentified caller without a declared reason",
      cs.undeclared_lenient(PREDS, declared=cs.LENIENT_BY_DESIGN) == [],
      str(cs.undeclared_lenient(PREDS, declared=cs.LENIENT_BY_DESIGN)))
check("B2 no declaration is stale — declared lenient and no longer lenient",
      cs.stale_declarations(PREDS, declared=cs.LENIENT_BY_DESIGN) == [],
      str(cs.stale_declarations(PREDS, declared=cs.LENIENT_BY_DESIGN)))
check("B3 every declared leniency carries a reason somebody can argue with",
      all(len(str(w).strip()) > 40 for w in cs.LENIENT_BY_DESIGN.values()))
check("B4 every stated non-decision carries one too",
      all(len(str(w).strip()) > 40 for w in cs.NOT_A_DECISION.values()))
check("B5 nothing is declared both a decision and not one",
      not (set(cs.NOT_A_DECISION) & set(cs.LENIENT_BY_DESIGN)))
check("B6 every name in either inventory really ships (no declaration about nothing)",
      all(n in PREDS for n in list(cs.LENIENT_BY_DESIGN) + list(cs.NOT_A_DECISION)),
      str([n for n in list(cs.LENIENT_BY_DESIGN) + list(cs.NOT_A_DECISION) if n not in PREDS]))
check("B7 a verdict dict is read from its `allow` key, not its truthiness",
      cs.permits_unidentified(lambda caller: {"allow": False}) is False)
check("B8 an (allowed, why) pair is read from its first element",
      cs.permits_unidentified(lambda caller: (True, "rbac off")) is True)
check("B9 something that is not a permission answer says so instead of permitting",
      cs.permits_unidentified(lambda caller: "a label") is None)


# ── §C the shipped gates ──────────────────────────────────────────────────────────────────────────
print("\n§C  every shipped gate, READ FROM THE TREE")
GATES = cs.lenient_gates_in_tree(APP)
check("C1 no gate returns on an unidentified caller without a declared reason",
      cs.undeclared_lenient_gates(GATES, declared=cs.LENIENT_GATES) == [],
      str(cs.undeclared_lenient_gates(GATES, declared=cs.LENIENT_GATES)))
check("C2 no gate declaration is stale",
      cs.stale_gate_declarations(GATES, declared=cs.LENIENT_GATES) == [],
      str(cs.stale_gate_declarations(GATES, declared=cs.LENIENT_GATES)))
check("C3 every declared lenient gate carries a reason",
      all(len(str(w).strip()) > 40 for w in cs.LENIENT_GATES.values()))
check("C4 ★ the EXACT set of lenient gates in the tree ★ — it is the declared set and nothing else, "
      "so a gate that joins or leaves names itself here rather than moving a number",
      set(GATES) == set(cs.LENIENT_GATES),
      str(sorted(set(GATES) ^ set(cs.LENIENT_GATES))) +
      " — if BOTH sides are empty the walk has stopped seeing gates and C1 passes vacuously, which "
      "is what E4's planted gate proves it has not")


# ── §D the probe's own finding, and the substantive rule ─────────────────────────────────────────
print("\n§D  the gate the probe found, and what leniency may never cover")
PO = os.path.join(APP, "modules", "asset", "purchase_orders.py")
po_src = open(PO, encoding="utf8").read()
po_fn = next((n for n in ast.walk(ast.parse(po_src))
              if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
              and n.name == "_require_po_admin"), None)
check("D1 the gate still exists under its own name", po_fn is not None)
if po_fn is not None:
    body = ast.unparse(po_fn)
    check("D2 it DEREFERENCES the one home rather than deciding again",
          "refuse_unknown_caller" in body)
    check("D3 it keeps no `if caller is None: return` of its own",
          not any(isinstance(s, ast.If) and "caller" in ast.dump(s.test)
                  and len(s.body) == 1 and isinstance(s.body[0], (ast.Return, ast.Pass))
                  for s in ast.walk(po_fn)))
    check("D4 ★ NO LOCKOUT ★ the LOOKUP-failed degrade is still there (§22)",
          any(isinstance(h, ast.ExceptHandler)
              and len(h.body) == 1 and isinstance(h.body[0], ast.Return)
              for h in ast.walk(po_fn)),
          "removing the except-branch degrade would start refusing requests that worked a second "
          "ago, which is a defect of equal weight to the one being fixed")
check("D5 ★ an act that SPENDS a stored credential is never declared lenient ★",
      not (set(cs.CREDENTIAL_SPENDING_GATES) & (set(cs.LENIENT_GATES) | set(cs.LENIENT_BY_DESIGN))),
      str(sorted(set(cs.CREDENTIAL_SPENDING_GATES) &
                 (set(cs.LENIENT_GATES) | set(cs.LENIENT_BY_DESIGN)))))
# The EXACT declared set, written out here as well as in the home: D5 is only as good as what it
# sweeps, and a gate quietly dropped from the home's tuple would make D5 pass by asking less.
CREDENTIAL_SPENDING_EXPECTED = {
    "app.modules.asset.purchase_orders._require_po_admin",
    "app.modules.supply.router._require_vendor_admin",
    "app.modules.supply.router._require_buyer",
    "app.modules.commcalc.router._require_import_admin",
}
check("D6 ★ the EXACT set D5 sweeps ★ — dropping a gate from it would make D5 pass by asking less",
      set(cs.CREDENTIAL_SPENDING_GATES) == CREDENTIAL_SPENDING_EXPECTED,
      str(sorted(set(cs.CREDENTIAL_SPENDING_GATES) ^ CREDENTIAL_SPENDING_EXPECTED)))
missing = []
for name in cs.CREDENTIAL_SPENDING_GATES:
    mod, _, fn = name.rpartition(".")
    path = os.path.join(BACKEND, *mod.split(".")) + ".py"
    if not os.path.exists(path):
        missing.append(name)
        continue
    if not any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn
               for n in ast.walk(ast.parse(open(path, encoding="utf8").read()))):
        missing.append(name)
check("D7 every credential-spending gate named really exists (the set is not stale)",
      not missing, str(missing))

# the ftp read, the last one that stripped a credential column by hand (§CORE-03's second control)
cc = open(os.path.join(APP, "modules", "commcalc", "router.py"), encoding="utf8").read()
ftp_fn = next((n for n in ast.walk(ast.parse(cc))
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and n.name == "get_ftp_config"), None)
check("D8 the ftp config read strips credential columns FROM THE REGISTRY, not by hand",
      ftp_fn is not None and "SECRET_COLUMNS" in ast.unparse(ftp_fn))


# ── §E negative controls ──────────────────────────────────────────────────────────────────────────
print("\n§E  the checks can go red")
check("E1 an undeclared lenient predicate is caught",
      cs.undeclared_lenient({"m.open": lambda caller: True}, declared={}) == ["m.open"])
check("E2 a reasonless declaration excuses nothing",
      cs.undeclared_lenient({"m.open": lambda caller: True}, declared={"m.open": "  "}) == ["m.open"])
check("E3 a stale predicate declaration is caught",
      cs.stale_declarations({"m.strict": lambda caller: bool(caller)},
                            declared={"m.strict": "x" * 50}) == ["m.strict"])
_tmp = os.path.join(BACKEND, ".harness_caller_standing_tmp")
os.makedirs(os.path.join(_tmp, "app", "modules", "planted"), exist_ok=True)
open(os.path.join(_tmp, "app", "modules", "planted", "__init__.py"), "w").close()
open(os.path.join(_tmp, "app", "modules", "planted", "g.py"), "w", encoding="utf8").write(
    "from fastapi import HTTPException\n\n\n"
    "def _require_planted(authorization, org_id):\n"
    "    uid = _uid_from_token(authorization)\n"
    "    caller = _resolve_caller(sb(), uid) if uid else None\n"
    "    if caller is None:\n"
    "        return\n"
    "    raise HTTPException(403, 'no')\n")
planted = cs.lenient_gates_in_tree(os.path.join(_tmp, "app"))
check("E4 a NEWLY PLANTED lenient gate is found by the tree walk",
      any(k.endswith("planted.g._require_planted") for k in planted), str(planted))
check("E5 and it is reported as undeclared",
      cs.undeclared_lenient_gates(planted, declared=cs.LENIENT_GATES) != [])
open(os.path.join(_tmp, "app", "modules", "planted", "g.py"), "w", encoding="utf8").write(
    "from fastapi import HTTPException\n\n\n"
    "def _resolver_only(authorization):\n"
    "    uid = _uid_from_token(authorization)\n"
    "    caller = _resolve_caller(sb(), uid) if uid else None\n"
    "    if caller is None:\n"
    "        return\n"
    "    return caller\n")
check("E6 ★ over-catch control ★ a RESOLVER that returns the caller is not a gate",
      cs.lenient_gates_in_tree(os.path.join(_tmp, "app")) == {},
      str(cs.lenient_gates_in_tree(os.path.join(_tmp, "app"))))
import shutil  # noqa: E402
shutil.rmtree(_tmp, ignore_errors=True)
check("E7 a predicate that RAISES on an unidentified caller counts as refusing, not as an error",
      cs.permits_unidentified(lambda caller: caller["role"] == "admin") is False)

print("\n" + "=" * 78)
print(f"caller standing lock: {len(FAILED)} failed")
if FAILED:
    for f in FAILED:
        print(f"  FAILED: {f}")
    sys.exit(1)
