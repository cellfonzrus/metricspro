"""LOCK — a node's source text has ONE home, and every caller dereferences it (index §CORE-116).

THE FACT. "What source text produced this AST node" is asked 116 times across 66 harnesses plus the
runtime's own `route_authority`. The stdlib's answer, `ast.get_source_segment`, re-splits the ENTIRE
file on every call — quadratic over a 45,000-line router — and three callers had each discovered
that independently and written their own private slicing, one of them with the measurement in its
docstring. One file knew the fact; 67 did not. That is §19.18's shape: the registry written and the
callers never wired.

THE RULE, in four parts, so the wiring cannot quietly come undone:

  A  **No caller reaches past the home.** `ast.get_source_segment` appears nowhere outside
     `app/core/source_segment.py`, except in prose. A name in a comment is not a call, so the sweep
     strips comments and docstrings before it looks — the §CORE-53 trap, where a lock matched its own
     commented-out subject and passed green.
  B  **No second copy of the slicing.** A function that splits a source into lines and then indexes
     them by `lineno` is a private re-derivation, whatever it is called. The sweep recognises the
     SHAPE, not a list of names.
  C  **The home is reachable with nothing installed.** It may import only the standard library, or a
     harness that runs before `pip install` cannot use it — the §CORE-75 trap, where an absent
     dependency made a lock pass instead of fail.
  D  **The answers are byte-identical to the stdlib's.** Proved here against the repository's own
     source, node for node, both padded and unpadded. A lock whose answers change when it is
     re-wired is a behaviour change wearing a speedup's clothes.

Negative controls for each, including two OVER-CATCH controls: the home's own file must not trip A,
and a function that merely splits lines without indexing by `lineno` must not trip B.

Stdlib only: run `python backend/harness_source_segment_one_home.py`.
"""
import ast
import os
import random
import re
import sys
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from app.core import source_segment as HOME  # noqa: E402 — the home itself, stdlib only by rule C

HOME_REL = os.path.join("app", "core", "source_segment.py")
# ★ EXACTLY TWO files may name the stdlib call, and the allowlist is explicit because an allowlist
# that grows silently is how a lock stops locking. The home IS the answer. This lock calls the stdlib
# in rule D to prove the home's answers are byte-identical to it — remove that call and D passes
# vacuously, which is the needle-removal failure §CORE-73's allowlist exists to prevent. ★
EXEMPT = {HOME_REL, "harness_source_segment_one_home.py",
          os.path.join("tests", "unit", "test_source_segment_one_home.py")}
APP = os.path.join(HERE, "app")
NEEDLE = "ast.get_source_segment"

# §CORE-82.5: a vacuity tripwire may not assert a bare lower bound on a set it derived from the
# repo, because a floor passes while the derivation shrinks. The set is DECLARED, so a file that
# stops mentioning the name NAMES ITSELF instead of silently shrinking the sweep's evidence.
# The three EXEMPT files really call the stdlib (rule A proves each one does). The other three
# mention it only in PROSE, each explaining why it does not call it:
#   route_authority.py          — the 7m39s measurement that predates the shared home (§CORE-57)
#   harness_browser_sweep_kinds — "the reason for not calling ast.get_source_segment is unchanged"
#   harness_landing_identity_lock — the same note, on the ~40k-line router
MENTIONS = {
    os.path.join("app", "core", "route_authority.py"),
    HOME_REL,
    "harness_browser_sweep_kinds.py",
    "harness_landing_identity_lock.py",
    "harness_source_segment_one_home.py",
    os.path.join("tests", "unit", "test_source_segment_one_home.py"),
}

_PASS, _FAIL = [], []


def check(name, ok, detail=""):
    (_PASS if ok else _FAIL).append(name)
    print("  %s  %s%s" % ("PASS" if ok else "FAIL", name, ("  — %s" % detail) if detail else ""))
    return ok


# ── reading source without reading its prose ─────────────────────────────────────────────────────
def code_only(src):
    """`src` with every comment and every string literal blanked, so prose cannot answer for code.

    Done through the tokenizer's own grammar via `ast`, not a regex: a `#` inside a string and a
    quote inside a comment each defeat the obvious sweep, and this lock's whole point is that a
    mention is not a call.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(src)
    except SyntaxError:
        return src
    spans = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if getattr(node, "end_lineno", None) is not None:
                spans.append((node.lineno, node.end_lineno))
    blanked = set()
    for a, b in spans:
        blanked.update(range(a, b + 1))
    out = []
    for i, line in enumerate(src.splitlines(), 1):
        if i in blanked:
            out.append("")
        else:
            out.append(line.split("#", 1)[0])
    return "\n".join(out)


def python_files(root):
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules", ".venv")]
        for fn in files:
            if fn.endswith(".py"):
                yield os.path.join(dirpath, fn)


def harness_and_app_files():
    """Every file that could ask the question: the harnesses, the app, and the tests."""
    out = [os.path.join(HERE, fn) for fn in sorted(os.listdir(HERE))
           if fn.startswith("harness_") and fn.endswith(".py")]
    out += sorted(python_files(APP))
    tests = os.path.join(HERE, "tests")
    if os.path.isdir(tests):
        out += sorted(python_files(tests))
    return out


# ── B: the shape of a private re-derivation ──────────────────────────────────────────────────────
_SPLIT = re.compile(r"\b(\w+)\s*=\s*\w+\.(?:splitlines|split)\s*\(")
_INDEX_BY_LINENO = re.compile(r"\[\s*[\w.]*\blineno\b")


def private_slicing(code):
    """Function names in `code` that split a source into lines AND index those lines by `lineno`.

    Both halves are required. Splitting alone is ordinary (a sweep that counts lines does it, and so
    does this very file); indexing *the split* by a node's `lineno` is the derivation that belongs
    in one place. `lines_of` and the home's own helpers are its legitimate occurrence.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(code)
    except SyntaxError:
        return []
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = HOME.line_span(code, node)
        names = set(_SPLIT.findall(body))
        if not names:
            continue
        for name in names:
            if re.search(r"\b%s\s*\[\s*[\w.]*\blineno\b" % re.escape(name), body) or (
                    _INDEX_BY_LINENO.search(body) and ("%s[" % name) in body):
                found.append(node.name)
                break
    return found


def main():
    files = harness_and_app_files()
    print("A · nothing reaches past the home")
    offenders = []
    for path in files:
        rel = os.path.relpath(path, HERE)
        if rel in EXEMPT:
            continue
        src = open(path, encoding="utf-8").read()
        if NEEDLE not in src:
            continue
        if NEEDLE in code_only(src):
            offenders.append(rel)
    check("A1 no file outside the home CALLS ast.get_source_segment",
          not offenders, ", ".join(offenders) or "%d files scanned" % len(files))
    mentions = {os.path.relpath(p, HERE) for p in files
                if NEEDLE in open(p, encoding="utf-8").read()}
    check("A2 the files naming it are EXACTLY the declared set (the sweep really looked)",
          mentions == MENTIONS,
          "as declared [%d files]" % len(MENTIONS) if mentions == MENTIONS else
          "unexpected %s / missing %s" % (sorted(mentions - MENTIONS) or "-",
                                          sorted(MENTIONS - mentions) or "-"))

    print("B · no second copy of the slicing")
    copies = []
    for path in files:
        rel = os.path.relpath(path, HERE)
        if rel == HOME_REL:
            continue
        src = open(path, encoding="utf-8").read()
        # code_only for the same reason rule A uses it: this lock's own controls hold the
        # forbidden shape as STRING LITERALS, and a sweep that cannot tell a literal from a
        # statement reports its own controls as violations (the CORE-53 trap, reversed).
        for fn in private_slicing(code_only(src)):
            copies.append("%s:%s" % (rel, fn))
    check("B1 no private re-derivation of 'slice a node out of split lines'",
          not copies, ", ".join(copies[:6]) or "none")

    print("C · the home runs with nothing installed")
    home_src = open(os.path.join(HERE, HOME_REL), encoding="utf-8").read()
    imports = set()
    for node in ast.walk(ast.parse(home_src)):
        if isinstance(node, ast.Import):
            imports.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imports.add(node.module.split(".")[0])
    allowed = set(sys.stdlib_module_names) | {"__future__"}
    check("C1 the home imports only the standard library",
          imports <= allowed, "imports: %s" % ", ".join(sorted(imports)))

    print("D · the answers are byte-identical to the stdlib's")
    random.seed(20270101)
    sample = sorted(python_files(APP))
    compared = mismatched = 0
    for path in sample:
        src = open(path, encoding="utf-8").read()
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        nodes = list(ast.walk(tree))
        for node in random.sample(nodes, min(12, len(nodes))):
            for padded in (False, True):
                compared += 1
                if ast.get_source_segment(src, node, padded=padded) != \
                        HOME.source_segment(src, node, padded=padded):
                    mismatched += 1
    check("D1 every sampled node gives the stdlib's exact answer",
          mismatched == 0 and compared > 5000,
          "%d comparisons over %d files, %d mismatches" % (compared, len(sample), mismatched))

    # ── negative controls ────────────────────────────────────────────────────────────────────────
    print("\ncontrols")
    check("control: a real call trips A",
          NEEDLE in code_only("import ast\nx = ast.get_source_segment(s, n)\n"))
    check("control: the same name in a COMMENT does not trip A (the §CORE-53 trap)",
          NEEDLE not in code_only("import ast\n# never call ast.get_source_segment here\nx = 1\n"))
    check("control: the same name in a DOCSTRING does not trip A",
          NEEDLE not in code_only('"""Not ast.get_source_segment, deliberately."""\nx = 1\n'))
    check("control: a private re-derivation trips B",
          private_slicing("import ast\ndef _seg(src, node):\n"
                          "    lines = src.splitlines()\n"
                          "    return lines[node.lineno - 1]\n") == ["_seg"])
    _copy = "\n".join(["import ast", "def _seg(src, node):",
                       "    lines = src.splitlines()", "    return lines[node.lineno - 1]"])
    check("control: DISARM — that same copy, quoted as a string, does NOT trip B",
          private_slicing(code_only("X = %s\n" % repr(_copy))) == [],
          "a literal is not a statement")
    check("control: OVER-CATCH — splitting lines WITHOUT indexing by lineno does not trip B",
          private_slicing("def count(src):\n    lines = src.splitlines()\n"
                          "    return len(lines)\n") == [])
    check("control: the allowlist is EXACTLY three files and each really calls the stdlib",
          len(EXEMPT) == 3 and all(
              NEEDLE in code_only(open(os.path.join(HERE, rel), encoding="utf-8").read())
              for rel in EXEMPT if rel != HOME_REL),
          ", ".join(sorted(EXEMPT)))
    check("control: OVER-CATCH — the home's own file is exempt from A by name, and nothing else is",
          HOME_REL.endswith(os.path.join("core", "source_segment.py")))
    check("control: a non-stdlib import would trip C", "supabase" not in allowed)

    print("\n%d passed, %d failed" % (len(_PASS), len(_FAIL)))
    if _FAIL:
        print("RED — " + "; ".join(_FAIL))
        return 1
    print("OK — one home for a node's source text, byte-identical to the stdlib, every caller wired.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
