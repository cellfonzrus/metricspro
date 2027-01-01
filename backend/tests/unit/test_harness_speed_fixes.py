"""§CORE-118 / §CORE-119 — the two CI-correctness fixes, each with the defect it reproduces.

§CORE-118: the tender-vocab lock re-derived the same view of a file for every question asked of it,
three times over (the comment strip, the per-def body, the statement RHS). Measured 12m 12s before
and 13.9s after, with a BYTE-IDENTICAL verdict.

§CORE-119: harness_connector_runnable asked an ordering question with `str.index`, which RAISES when
its needle is gone. The scanned line legitimately grew two conditions, so the harness died at its
first check and took the seven after it with it — and nobody saw, because it was not in CI.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import harness_tender_vocab_lock as T  # noqa: E402


SRC = (
    "import os\n"
    "A = 1\n"
    "CARDS = (\n"
    '    "visa",\n'
    '    "amex",\n'
    ")\n"
    "\n"
    "def outer(x):\n"
    '    """a docstring"""\n'
    "    # a comment\n"
    "    def inner():\n"
    "        return 2\n"
    "    return inner\n"
    "\n"
    "def outer(y):\n"
    "    return 3\n"
)


# ── §CORE-118: the cached derivations answer exactly what the uncached ones did ───────────────────
def test_code_is_pure_so_caching_it_cannot_change_an_answer():
    first = T.code(SRC)
    assert T.code(SRC) == first
    assert '"""a docstring"""' not in first and "# a comment" not in first


def test_func_body_still_returns_the_FIRST_def_of_a_repeated_name():
    """REGRESSION: a name→body map built without `setdefault` would hand back the LAST def.

    This file really does define `outer` twice, which is what the one-pass build has to get right.
    """
    body = T.func_body(SRC, "outer")
    assert body.startswith("def outer(x):")
    assert "return 3" not in body


def test_func_body_takes_the_whole_block_including_a_nested_def():
    body = T.func_body(SRC, "outer")
    assert "def inner():" in body and "return inner" in body


def test_func_body_of_an_absent_name_is_empty_never_an_error():
    assert T.func_body(SRC, "nowhere") == ""


def test_stmt_rhs_keeps_the_continuation_lines_and_stops_at_column_zero():
    body = T.code(SRC)
    start = body.index("CARDS =")
    rhs = T._stmt_rhs(body, start)
    assert "visa" in rhs and "amex" in rhs
    assert "def outer" not in rhs


def test_stmt_rhs_of_a_single_line_assignment_is_that_line():
    body = "A = 1\nB = 2\n"
    assert T._stmt_rhs(body, 0) == "A = 1"


def test_stmt_rhs_at_the_end_of_a_file_without_a_trailing_newline():
    body = "A = 1"
    assert T._stmt_rhs(body, 0) == "A = 1"


def test_word_lists_still_finds_a_two_word_tender_list():
    syms = dict(T.word_lists(SRC))
    assert "CARDS" in syms and set(syms["CARDS"]) == {"visa", "amex"}


# ── §CORE-119: a missing anchor is a finding, not an exception ────────────────────────────────────
def test_the_connector_harness_no_longer_asks_an_ordering_with_str_index():
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    text = open(os.path.join(here, "harness_connector_runnable.py"), encoding="utf-8").read()
    # A MENTION IS NOT A CALL (§CORE-53): the docstring above `at` QUOTES the broken form to explain
    # it, and a plain substring search fails on a file that is correct. Read the syntax tree.
    import ast
    called = {ast.unparse(n.func) for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Call)}
    assert "SCAN.index" not in called, "str.index raises; a gate must report"
    assert "at" in called and "def at(src, needle" in text


def test_the_connector_harness_is_wired_into_ci():
    """It crashed unnoticed because it was on harness_unrun_pending.txt — not a gate at all."""
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    repo = os.path.dirname(here)
    pending = open(os.path.join(here, "harness_unrun_pending.txt"), encoding="utf-8").read()
    assert "harness_connector_runnable.py" not in pending
    wf = open(os.path.join(repo, ".github/workflows/tests.yml"), encoding="utf-8").read()
    assert "harness_connector_runnable.py" in wf
