"""THE LOCK — a reserved number has ONE home, and both collision gates dereference it (§CORE-120).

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
    out = set()
    for node in ast.walk(_scope(text, func_name)):
        if isinstance(node, ast.Call):
            out.add(ast.unparse(node.func))
    return out


def _scope(text, func_name=None):
    """The whole module, or one function of it; an absent name yields an EMPTY module, never a raise."""
    tree = ast.parse(text)
    if not func_name:
        return tree
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func_name:
            return node
    return ast.parse("")


def names_in(text, func_name=None):
    """Every dotted NAME a function really mentions in code — a call or a bare dereference.

    A function that takes the shared answer as an injected argument and defaults it to the home
    does not CALL `number_claims.claimed_numbers`; it names it. Both are wiring, and a check that
    only looked for calls would read a correctly-wired gate as un-wired.
    """
    out = set()
    for node in ast.walk(_scope(text, func_name)):
        if isinstance(node, ast.Attribute):
            try:
                out.add(ast.unparse(node))
            except Exception:
                pass
    return out


def main():
    print("A · the SECTION gate asks the one home")
    sg = src(SECTION_GATE)
    # Both take the answer as an INJECTED argument so their negative controls stay hermetic, and
    # DEFAULT it to the home. So the wiring to prove is the dereference, not a direct call: a
    # function that stopped naming `number_claims.claimed_numbers` at all has un-wired itself.
    check("A1 check_scheme_closed dereferences number_claims.claimed_numbers",
          "number_claims.claimed_numbers" in names_in(sg, "check_scheme_closed"))
    check("A2 the allocator (next_id) dereferences it too — a read of the index alone cannot see "
          "another branch",
          "number_claims.claimed_numbers" in names_in(sg, "next_id"))
    check("A3 the gate reports a stale claim rather than ignoring it",
          "number_claims.stale" in calls_in(sg))

    print("B · the MIGRATION gate asks the one home")
    mg = src(MIGRATION_GATE)
    mc = calls_in(mg)
    check("B1 it dereferences number_claims.stale", "number_claims.stale" in mc)
    check("B2 it dereferences number_claims.claimed_migrations",
          "number_claims.claimed_migrations" in mc)

    print("C · one home — nobody else reads the claim folder")
    # THE FIRST DRAFT OF THIS CHECK DID NOT CHECK WHAT IT CLAIMED, and a review said so: it read only
    # backend/*.py and only accepted a literal whose value was EXACTLY "index_claims", so a second
    # reader spelling `os.path.join(REPO, "docs/index_claims")` -- the more natural form -- or living
    # one directory down passed it green. It now walks every .py in the repository and matches any
    # literal CONTAINING the folder name.
    others, scanned = [], 0
    for base, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__", ".next",
                                                "venv", ".venv", "scratchpad")]
        for fn in sorted(files):
            if not fn.endswith(".py"):
                continue
            rel = os.path.relpath(os.path.join(base, fn), REPO)
            # The unit test MUST name the folder: it builds a temporary one to prove the reader.
            if rel in (os.path.join("backend", HOME),
                       os.path.join("backend", os.path.basename(__file__)),
                       os.path.join("backend", "tests", "unit", "test_number_claims.py")):
                continue
            try:
                text = open(os.path.join(base, fn), encoding="utf-8").read()
            except (OSError, UnicodeDecodeError):
                continue
            scanned += 1
            if CLAIM_DIR_NEEDLE not in text:
                continue
            # A MENTION IS NOT A READ (index §CORE-53): a comment or docstring explaining the
            # mechanism must not trip this, so only a real string literal counts.
            try:
                tree = ast.parse(text)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                        and CLAIM_DIR_NEEDLE in node.value:
                    others.append(rel)
                    break
    check("C1 only number_claims.py names the claim folder, over the WHOLE repository",
          not others, ", ".join(others))
    check("C2 the sweep really read the repository (a walk that found nothing proves nothing)",
          scanned > 200, "%d python files scanned" % scanned)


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
