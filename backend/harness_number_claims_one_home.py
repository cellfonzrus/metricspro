"""THE LOCK — a reserved number has ONE home, and both collision gates dereference it (§CORE-119).

CLAUDE.md, "A fix is a DESIGN fix": *"Lock it so it cannot un-wire ... A design fix ships with a
check that FAILS THE BUILD if a caller stops dereferencing the shared fact, or if a second copy
appears."* Writing the registry without wiring the callers to it is not a fix at all -- it has
happened in this repository three times (index §19.18), so this lock exists before the mechanism is
trusted.

WHAT FAILS THE BUILD
  (A) THE SECTION GATE ASKS. `harness_index_section_register.check_scheme_closed` calls
      `number_claims.claimed_numbers`, and `next_id` calls it too. Un-wire either and the gapless
      rule goes back to forcing two branches onto one number.
  (B) THE MIGRATION GATE ASKS. `harness_unique_numbers_lock` calls `number_claims.stale` and
      `number_claims.claimed_migrations`. The migration collision is the worse of the two, so its
      gate is checked separately rather than assumed to follow the section one.
  (C) ONE HOME. Nobody but `number_claims` reads `docs/index_claims` -- a second reader is a second
      answer to "is this number taken", which is the defect the registry exists to end.
  (D) STDLIB ONLY. These harnesses run before `pip install`; a dependency here would make the lock
      pass by being un-importable (the §CORE-75 trap).

  EVERY WIRING CHECK READS A REAL CALL OUT OF `ast`, NEVER A REGEX over the text. A lock whose first
  draft matched its subject with a regex read GREEN when the wiring line was COMMENTED OUT (index
  §CORE-53 / §CORE-101): the text still matched inside the comment. A commented-out call is kept
  here as a negative control.
"""
import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

HOME = "number_claims.py"
SECTION_GATE = "harness_index_section_register.py"
MIGRATION_GATE = "harness_unique_numbers_lock.py"
CLAIM_DIR_NEEDLE = "index_claims"

_P, _F = 0, 0


def check(label, ok, detail=""):
    global _P, _F
    if ok:
        _P += 1
        print("  PASS  %s" % label)
    else:
        _F += 1
        print("  FAIL  %s   %s" % (label, str(detail)[:300]))


def src(rel):
    with open(os.path.join(HERE, rel), encoding="utf-8") as fh:
        return fh.read()


def calls_in(text, func_name=None):
    """{'a.b', 'c'} — every call REALLY made, read out of the syntax tree.

    A call inside a comment or a string is not a call, and this is the whole reason the check reads
    `ast` rather than searching the text.
    """
    tree = ast.parse(text)
    scope = tree
    if func_name:
        scope = None
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func_name:
                scope = node
                break
        if scope is None:
            return set()
    out = set()
    for node in ast.walk(scope):
        if isinstance(node, ast.Call):
            out.add(ast.unparse(node.func))
    return out


def main():
    print("A · the SECTION gate asks the one home")
    sg = src(SECTION_GATE)
    check("A1 check_scheme_closed dereferences number_claims.claimed_numbers",
          "number_claims.claimed_numbers" in calls_in(sg, "check_scheme_closed"))
    check("A2 the allocator (next_id) dereferences it too — a read of the index alone cannot see "
          "another branch",
          "number_claims.claimed_numbers" in calls_in(sg, "next_id"))
    check("A3 the gate reports a stale claim rather than ignoring it",
          "number_claims.stale" in calls_in(sg))

    print("B · the MIGRATION gate asks the one home")
    mg = src(MIGRATION_GATE)
    mc = calls_in(mg)
    check("B1 it dereferences number_claims.stale", "number_claims.stale" in mc)
    check("B2 it dereferences number_claims.claimed_migrations",
          "number_claims.claimed_migrations" in mc)

    print("C · one home — nobody else reads the claim folder")
    others = []
    for fn in sorted(os.listdir(HERE)):
        if not fn.endswith(".py") or fn in (HOME, os.path.basename(__file__)):
            continue
        text = src(fn)
        if CLAIM_DIR_NEEDLE not in text:
            continue
        # A MENTION IS NOT A READ (index §CORE-53): only a real string literal naming the folder in
        # a path expression counts, so a comment explaining the mechanism does not trip this.
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                    and node.value.strip("/") == CLAIM_DIR_NEEDLE:
                others.append(fn)
                break
    check("C1 only number_claims.py names the claim folder", not others, ", ".join(others))

    print("D · the home is importable before pip install")
    third = []
    for node in ast.walk(ast.parse(src(HOME))):
        if isinstance(node, ast.Import):
            third += [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            third.append(node.module.split(".")[0])
    allowed = set(sys.stdlib_module_names) | {"harness_index_section_register"}
    bad = sorted(set(third) - allowed)
    check("D1 number_claims imports only the standard library", not bad, bad)

    print("controls")
    check("control: a COMMENTED-OUT call is not a call — the regex draft of this lock read green "
          "on exactly that",
          "number_claims.claimed_numbers" not in
          calls_in("def f():\n    # number_claims.claimed_numbers('CORE')\n    return 1\n", "f"))
    check("control: the same call written as a STRING is not a call either",
          "number_claims.stale" not in
          calls_in('def f():\n    return "number_claims.stale(x)"\n', "f"))
    check("control: ARMED — a gate that really calls it is seen",
          "number_claims.claimed_numbers" in
          calls_in("def f():\n    return number_claims.claimed_numbers('CORE')\n", "f"))
    check("control: a function the file does not have answers empty, never raises",
          calls_in("x = 1\n", "not_here") == set())

    print("\n%d passed, %d failed" % (_P, _F))
    if _F:
        print("\nA registry nobody dereferences is not a fix. Re-wire the gate, or say in the pull "
              "request what replaced it.")
        return 1
    print("OK — one home for a reserved number, and both collision gates read it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
