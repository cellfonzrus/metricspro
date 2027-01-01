"""Unit tests for the one home of "what source text produced this node" (index §CORE-116).

The two that matter most are the two traps a hand-rolled version walks into: `str.splitlines` is not
the parser's idea of a line, and `col_offset` is a UTF-8 byte offset rather than a character index.
Both are asserted against the stdlib's own answer, because "the same as the stdlib" is the contract.
"""
import ast
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from app.core.source_segment import (  # noqa: E402
    decorated_function_source,
    function_source,
    functions_by_name,
    line_span,
    line_span_from_lines,
    lines_of,
    source_segment,
    span_bounds,
)

SRC = '''\
import os


@decorator("x")
def alpha(a, b):
    """Doc."""
    return a + b


def beta():
    return "—"


class C:
    def gamma(self):
        return 1
'''


def _node(src, name):
    return next(n for n in ast.walk(ast.parse(src))
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)


# ── the contract: identical to the stdlib ────────────────────────────────────────────────────────
def test_every_node_matches_the_stdlib_unpadded_and_padded():
    tree = ast.parse(SRC)
    nodes = [n for n in ast.walk(tree) if getattr(n, "end_col_offset", None) is not None]
    assert len(nodes) > 10
    for n in nodes:
        for padded in (False, True):
            assert source_segment(SRC, n, padded=padded) == \
                ast.get_source_segment(SRC, n, padded=padded)


def test_a_node_without_position_information_returns_none_like_the_stdlib():
    n = ast.Name(id="x")
    assert source_segment(SRC, n) is None
    assert ast.get_source_segment(SRC, n) is None


# ── trap 1: the parser's idea of a line ──────────────────────────────────────────────────────────
def test_a_form_feed_does_not_start_a_new_line():
    """`str.splitlines` breaks on \\f and the parser does not — the off-by-one-line trap."""
    src = "x = 1\n# page\fbreak\ny = 2\n"
    assert len(src.splitlines()) == 4          # what the naive version believes
    assert len(lines_of(src)) == 4             # three real lines + the regex's empty tail
    assert [ln.rstrip("\n") for ln in lines_of(src)][:3] == ["x = 1", "# page\fbreak", "y = 2"]
    for n in ast.walk(ast.parse(src)):
        if getattr(n, "end_col_offset", None) is not None:
            assert source_segment(src, n) == ast.get_source_segment(src, n)


def test_other_unicode_line_breaks_do_not_start_a_new_line_either():
    src = "s = 'a\\u2028b'\ny = 2\n"
    for n in ast.walk(ast.parse(src)):
        if getattr(n, "end_col_offset", None) is not None:
            assert source_segment(src, n) == ast.get_source_segment(src, n)


# ── trap 2: byte offsets ─────────────────────────────────────────────────────────────────────────
def test_a_non_ascii_character_does_not_shift_the_slice():
    src = 'x = "—★—" + "tail"\n'
    call = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.BinOp))
    assert source_segment(src, call) == ast.get_source_segment(src, call)
    assert source_segment(src, call) == '"—★—" + "tail"'


def test_an_accented_comment_before_the_node_does_not_shift_it():
    src = "# café señor — naïve\ndef f():\n    return 1\n"
    n = _node(src, "f")
    assert source_segment(src, n) == ast.get_source_segment(src, n)


# ── the cache is keyed on the text, never on an object address ───────────────────────────────────
def test_two_equal_sources_share_one_split_and_two_different_ones_do_not():
    a = "x = 1\ny = 2\n"
    b = "x = 1\n" + "y = 2\n"          # equal text, a different object
    assert lines_of(a) is lines_of(b)  # one cache entry, keyed on the value
    assert lines_of("z = 3\n") != lines_of(a)


def test_the_split_cannot_be_mutated_by_a_caller():
    assert isinstance(lines_of("x = 1\n"), tuple)


# ── line_span and the decorator question ─────────────────────────────────────────────────────────
def test_line_span_returns_whole_lines_and_ignores_columns():
    n = _node(SRC, "alpha")
    span = line_span(SRC, n)
    assert span.startswith("def alpha(a, b):")
    assert span.endswith("return a + b")
    assert "@decorator" not in span


def test_with_decorators_includes_the_decorator_line():
    n = _node(SRC, "alpha")
    assert line_span(SRC, n, with_decorators=True).startswith('@decorator("x")')
    assert span_bounds(n, True)[0] < span_bounds(n, False)[0]


def test_a_function_with_no_decorator_is_unchanged_by_the_flag():
    n = _node(SRC, "beta")
    assert line_span(SRC, n, True) == line_span(SRC, n, False)


def test_line_span_from_lines_agrees_with_line_span():
    n = _node(SRC, "alpha")
    assert line_span_from_lines(SRC.splitlines(), n) == line_span(SRC, n)


# ── the named-function answers the six copies each had ───────────────────────────────────────────
def test_function_source_finds_a_top_level_function():
    assert function_source(SRC, "beta").startswith("def beta():")


def test_function_source_does_not_see_a_method_unless_asked():
    assert function_source(SRC, "gamma") is None
    assert function_source(SRC, "gamma", top_level_only=False).strip().startswith("def gamma")


def test_each_caller_keeps_its_own_answer_for_a_miss():
    assert function_source(SRC, "nope") is None
    assert function_source(SRC, "nope", default="") == ""


def test_decorated_function_source_matches_on_the_unparsed_decorator():
    # the file writes @decorator("x"); ast.unparse normalises it to decorator('x'), which is
    # exactly why the needle is matched against the unparsed form and not against the raw text.
    assert decorated_function_source(SRC, "decorator").startswith("def alpha")
    assert decorated_function_source(SRC, "'x'").startswith("def alpha")
    assert decorated_function_source(SRC, '"x"', default="") == ""
    assert decorated_function_source(SRC, "/nothing", default="") == ""


def test_functions_by_name_covers_nested_functions_by_default():
    assert set(functions_by_name(SRC)) == {"alpha", "beta", "gamma"}
    assert set(functions_by_name(SRC, top_level_only=True)) == {"alpha", "beta"}


# ── the lock itself ──────────────────────────────────────────────────────────────────────────────
def test_the_lock_is_green_on_this_tree():
    import harness_source_segment_one_home as L
    assert L.main() == 0


# ── keepends ─────────────────────────────────────────────────────────────────────────────────────
def test_keepends_reproduces_the_endings_kept_form_exactly():
    """Six of the twelve private copies joined `splitlines(True)`; this must equal that byte for byte."""
    n = _node(SRC, "alpha")
    want = "".join(SRC.splitlines(keepends=True)[n.lineno - 1:n.end_lineno])
    assert line_span(SRC, n, keepends=True) == want


def test_a_needle_that_includes_its_newline_is_found_only_with_keepends():
    """A reader that searches for a LINE searches for its ending too."""
    src = "def f(period, org_id):\n    return _run(period, org_id)\n"
    n = _node(src, "f")
    needle = "    return _run(period, org_id)\n"
    assert needle in line_span(src, n, keepends=True)
    assert needle not in line_span(src, n)


def test_function_source_passes_keepends_through():
    n = _node(SRC, "beta")
    want = "".join(SRC.splitlines(keepends=True)[n.lineno - 1:n.end_lineno])
    assert function_source(SRC, "beta", keepends=True) == want


# ── §CORE-82.5: the vacuity tripwire declares its set, it does not bound it ───────────────────────
def test_the_mention_set_is_declared_not_bounded():
    """A bare `len(mentions) >= 2` passed while the set shrank; CI's subject-set lock caught it.

    The repair is the house rule: DECLARE the set, so a file that stops naming the stdlib call
    names itself instead of quietly reducing the evidence that the sweep looked at anything.
    """
    import harness_source_segment_one_home as L
    src = open(L.__file__, encoding="utf-8").read()
    assert "len(mentions) >=" not in src, "a lower bound came back"
    assert isinstance(L.MENTIONS, set) and len(L.MENTIONS) >= 3


def test_the_declared_mention_set_is_what_the_repo_actually_holds():
    import os
    import harness_source_segment_one_home as L
    found = {os.path.relpath(p, L.HERE) for p in L.harness_and_app_files()
             if L.NEEDLE in open(p, encoding="utf-8").read()}
    assert found == L.MENTIONS


def test_every_exempt_file_is_also_a_mention():
    """Rule A's allowlist exists because those files CALL it, so each must also name it."""
    import harness_source_segment_one_home as L
    assert L.EXEMPT <= L.MENTIONS
