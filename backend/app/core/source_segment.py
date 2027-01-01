"""ONE HOME — a node's source text, sliced from lines that were split ONCE.

★ **THE MEASUREMENT, because this is a cost nobody could see.** `ast.get_source_segment(src, node)`
re-splits the ENTIRE file into lines on every single call. In a 45,000-line router with 2,878 nodes
to read that is quadratic: `harness_carrier_lens_one_home` spent **83 of its 87 seconds inside
`ast._splitlines_no_ff`** — 95% of its runtime — to answer 2,878 questions whose shared input never
changed. Seven harnesses of this shape account for about **38% of every pull request's CI minutes**
(index §CORE-113's table). Measured 2027-01-01: 300 nodes of `commcalc/router.py` take **2.90s**
through the stdlib and **0.0218s** here, the same answers, 133x. ★

★★ **AND THE FACT ALREADY HAD A HOME — with the measurement written beside it.** `route_authority`
has carried its own private `_seg` since 2026-11-29 (§CORE-57), whose docstring says in as many
words: *"NOT `ast.get_source_segment`, deliberately: that re-splits the WHOLE file on every call,
which made this sweep take 7m39s ... a gate nobody can afford to run is a gate that gets taken out."*
One file learned the fact and 67 other callers never heard it. That is §19.18's shape exactly — the
registry written and the callers not wired — and it is why this module exists instead of a 68th
private copy. ★★

**BYTE-IDENTICAL, not merely similar.** A lock whose answers change when it is re-wired is a
behaviour change wearing a speedup's clothes, so `source_segment` reproduces CPython's algorithm
rather than an approximation of it, and the proof harness asserts equality node-for-node over the
repository's own source. Two details are where a hand-rolled version goes wrong, and both were hit
while writing this:

  1. **`str.splitlines()` is NOT the parser's idea of a line.** It breaks on form feed, vertical tab,
     `\\x1c`-`\\x1e`, `\\u2028` and `\\u2029`; the parser does not. A single `\\f` anywhere in a file
     shifts every line number after it, and the segments come back off by one line — silently, and
     only in the files that contain one. `lines_of` uses the parser's own rule.
  2. **`col_offset` is a UTF-8 BYTE offset, not a character index.** Slicing the string directly is
     right until a line contains a non-ASCII character — `—`, `★`, an accented name in a comment —
     and then the segment is cut in the wrong place. Every slice here goes through `.encode()`.

**WHAT EACH ANSWER IS FOR.** `source_segment` when the text will be re-parsed or compared exactly.
`line_span` when the reader only searches the text for a NAME, which is what most sweeps do: it is
line-granular, ignores columns, and is what `route_authority` already wanted. Picking `line_span`
is a statement that columns do not matter to that reader, not a shortcut.

Stdlib only — `ast` and `re` — so a harness that runs with nothing installed can import it.
Locked by `backend/harness_source_segment_one_home.py` (index §CORE-116).
"""
from __future__ import annotations

import ast
import functools
import re

# The parser's own notion of a line: keep the ending, never break on form feed or the other
# characters `str.splitlines` treats as newlines. Same pattern CPython's `ast` module uses.
_LINE = re.compile(r"(.*?(?:\r\n|\n|\r|$))")

# How many distinct source texts to remember. A sweep reads a handful of files and asks thousands of
# questions of each, so this is about reuse within one file, not about holding the tree in memory.
_CACHE_SIZE = 32


@functools.lru_cache(maxsize=_CACHE_SIZE)
def lines_of(source: str) -> tuple[str, ...]:
    """The file's lines, endings kept, split the parser's way — computed ONCE per source text.

    A tuple, not a list, so a caller cannot mutate what every other caller is about to read.
    """
    return tuple(m[0] for m in _LINE.finditer(source))


def source_segment(source: str, node: ast.AST, *, padded: bool = False) -> str | None:
    """The source text that produced `node` — byte-identical to `ast.get_source_segment`.

    Returns None on a node with no position information, exactly as the stdlib does.
    """
    try:
        if node.end_lineno is None or node.end_col_offset is None:  # type: ignore[attr-defined]
            return None
        lineno = node.lineno - 1  # type: ignore[attr-defined]
        end_lineno = node.end_lineno - 1  # type: ignore[attr-defined]
        col_offset = node.col_offset  # type: ignore[attr-defined]
        end_col_offset = node.end_col_offset  # type: ignore[attr-defined]
    except AttributeError:
        return None

    lines = lines_of(source)
    if end_lineno >= len(lines):
        return None

    # Byte offsets, not character indexes. See the module docstring, detail 2.
    if end_lineno == lineno:
        return lines[lineno].encode()[col_offset:end_col_offset].decode()

    padding = ""
    if padded:
        head = lines[lineno].encode()[:col_offset].decode()
        padding = "".join(c if c in "\f\t" else " " for c in head)

    first = padding + lines[lineno].encode()[col_offset:].decode()
    last = lines[end_lineno].encode()[:end_col_offset].decode()
    return "".join([first, *lines[lineno + 1:end_lineno], last])


def span_bounds(node: ast.AST, with_decorators: bool = False) -> tuple[int, int]:
    """(first line, last line) of `node`, 0-based and half-open — the ONE rule for "which lines".

    `with_decorators` starts at the first decorator instead of at `def`. A reader that asks whether a
    handler is decorated (`@router.get(...)`) needs them; a reader that searches the body does not,
    and including them would let a decorator's own text answer a question about the body. Both
    callers existed here with their own arithmetic, which is why the rule is a named function.
    """
    lineno = int(getattr(node, "lineno", 1))
    if with_decorators:
        decs = getattr(node, "decorator_list", ()) or ()
        if decs:
            lineno = min(int(getattr(d, "lineno", lineno)) for d in decs)
    start = max(lineno - 1, 0)
    end = int(getattr(node, "end_lineno", None) or getattr(node, "lineno", 1))
    return start, max(end, start)


def line_span(source: str, node: ast.AST, with_decorators: bool = False,
              keepends: bool = False) -> str:
    """`node`'s WHOLE lines — for a reader that searches the text for a name.

    Line-granular on purpose: columns are ignored, so the first and last lines come back entire. Use
    it only where the reader does a name search and never a re-parse or an exact comparison.

    ★ `keepends` IS NOT COSMETIC, and assuming it was is the one mistake this change actually made.
    The twelve private copies split two ways — six joined with line endings kept and six without —
    and the difference looks harmless while every reader does a substring search. It is not:
    `harness_commcalc_recompute_guard` searches for `"    return _run_calculation(period, org_id)\n"`,
    **trailing newline included**, so the endings-stripped answer does not contain it and a check
    green for months went red. A reader that searches for a LINE searches for its ending too, so each
    caller keeps the form it had. Nothing static catches this class; running all 77 rewired harnesses
    against their own output on `origin/main` is what caught it. ★
    """
    lines = lines_of(source)
    start, end = span_bounds(node, with_decorators)
    if keepends:
        return "".join(lines[start:end])
    return "\n".join(line.rstrip("\r\n") for line in lines[start:end])


def line_span_from_lines(lines, node: ast.AST, with_decorators: bool = False) -> str:
    """`line_span` for a caller that already holds a list of lines (no endings assumed).

    Kept because `route_authority` threads a pre-split list through its own call chain; it is the
    same answer, reached from the same rule, and NOT a second derivation of it.
    """
    start, end = span_bounds(node, with_decorators)
    return "\n".join(line.rstrip("\r\n") for line in lines[start:end])


def functions_by_name(source: str, with_decorators: bool = False, top_level_only: bool = False):
    """{name: its source lines} for the module's functions — the shape three sweeps each built.

    ★ Not merely a convenience. Each of those three cached its own map, and one of them keyed the
    cache on `id(source)` — a CPython object address, which is REUSED once the first string is
    collected, so a second file could be handed the first file's functions. `lines_of`'s cache is
    keyed on the text itself and cannot do that. ★
    """
    tree = ast.parse(source)
    nodes = tree.body if top_level_only else ast.walk(tree)
    out = {}
    for n in nodes:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[n.name] = line_span(source, n, with_decorators)
    return out


def _function_nodes(source: str, top_level_only: bool):
    tree = ast.parse(source)
    nodes = tree.body if top_level_only else ast.walk(tree)
    for n in nodes:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield n


def function_source(source: str, name: str, with_decorators: bool = False,
                    top_level_only: bool = True, default=None, keepends: bool = False):
    """One named function's source lines, or `default` when there is no such function.

    ★ Six harnesses each wrote this, found by the lock's SHAPE sweep rather than by searching for
    `ast.get_source_segment` — none of them mentioned it. `default` and `keepends` are both parameters
    because the six disagreed on both: three returned `""` for a miss and three `None`, and three kept
    line endings where three did not. Each caller keeps the answer it had rather than being quietly
    changed — see `line_span`'s note for what happened when one of them did not. ★
    """
    for node in _function_nodes(source, top_level_only):
        if node.name == name:
            return line_span(source, node, with_decorators, keepends)
    return default


def decorated_function_source(source: str, needle: str, with_decorators: bool = False,
                              top_level_only: bool = True, default=None):
    """The source of the first function one of whose decorators contains `needle`.

    `needle` is matched against `ast.unparse` of the decorator, not against raw text, so spacing and
    quote style in the file cannot change the answer.
    """
    for node in _function_nodes(source, top_level_only):
        for dec in getattr(node, "decorator_list", ()) or ():
            if needle in ast.unparse(dec):
                return line_span(source, node, with_decorators)
    return default
