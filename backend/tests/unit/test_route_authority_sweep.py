"""Unit: the platform route-authority sweep (§CORE-57) — DB-free, pure AST over written source.

The lock `harness_route_authority_platform.py` asserts the SHIPPED tree's answers. These tests
assert the MECHANISM over source written here, so a claim about it can fail for its own reason
rather than because a real module changed.

Three claims, each the fix for something that actually happened:
  1. the sweep has no opt-in — a module nobody registered is still measured (§CORE-57.3);
  2. "cannot ask" is vocabulary-free — it needs no module's gate words (owner directive 2026-10-30);
  3. ★ prose cannot satisfy the gate search ★ — the hole the disarm test found in the control
     itself, where deleting a gate call left the lock green because the docstring still named it
     (§CORE-57.5).
"""
import pytest

from app.core import route_authority as ra

ROUTER = '''from fastapi import APIRouter, Depends, Header
router = APIRouter()


@router.post("/blind")
def blind(org_id: str = ""):
    return {"ok": True}


@router.post("/asks")
def asks(authorization: str = Header(default=""), org_id: str = ""):
    _require_buyer(authorization, org_id)
    return {"ok": True}


@router.post("/depends")
def by_dependency(caller=Depends(lambda: None), org_id: str = ""):
    return {"ok": True}


@router.post("/prose")
def prose(authorization: str = Header(default=""), org_id: str = ""):
    """GATED by _require_buyer, says this sentence, which calls nothing."""
    # _require_buyer(authorization, org_id)
    return {"ok": True}


@router.get("/read")
def a_read(org_id: str = ""):
    return {"rows": []}
'''


@pytest.fixture
def module_dir(tmp_path):
    (tmp_path / "router.py").write_text(ROUTER, encoding="utf-8")
    return str(tmp_path)


def _by_key(module_dir, gates=("_require_buyer",)):
    return {r["key"]: r for r in ra.classify_routes(module_dir, gates=gates, secret_gates=())}


# ── 1. no opt-in ──────────────────────────────────────────────────────────────────────────────────

def test_the_sweep_finds_a_module_nobody_registered(tmp_path, module_dir):
    """The class §CORE-57 fixes: a module is measured because it EXISTS, not because somebody
    remembered to write a lock for it."""
    rows = {r["module"]: r for r in ra.sweep_platform(str(tmp_path.parent))}
    me = rows[tmp_path.name]
    assert me["declared"] is False, "a module with no route_authority.py must say so, not be skipped"
    assert me["routes"] == 5
    assert me["writes_cannot_ask"] == 1, me


def test_the_sweep_needs_only_the_root(tmp_path):
    with pytest.raises(ValueError):
        ra.sweep_platform("")
    with pytest.raises(ValueError):
        ra.sweep_platform(str(tmp_path / "does-not-exist"))


# ── 2. vocabulary-free, and the required argument that keeps it honest ────────────────────────────

def test_cannot_ask_is_decided_without_any_gate_words(tmp_path, module_dir):
    """`sweep_platform` must reach its answer with NO module's vocabulary, or it would answer one
    module's question with another's — the shape that read 1,034 handsets as zero."""
    me = {r["module"]: r for r in ra.sweep_platform(str(tmp_path.parent))}[tmp_path.name]
    assert me["writes_cannot_ask"] == 1
    # /blind is the only write with neither an `authorization` parameter nor a Depends default.
    rows = _by_key(module_dir)
    assert rows["POST /blind"]["takes_authorization"] is False
    assert rows["POST /blind"]["has_dependency"] is False
    assert rows["POST /depends"]["has_dependency"] is True, "a Depends() default is a way to ask"


def test_a_caller_with_no_vocabulary_gets_no_answer(module_dir):
    """§CORE-55's required-argument rule, unchanged by this work."""
    with pytest.raises(ValueError):
        ra.classify_routes(module_dir, gates=None, secret_gates=())
    with pytest.raises(ValueError):
        ra.classify_routes(module_dir, gates=(), secret_gates=None)


# ── 3. ★ prose cannot satisfy the gate search ★ ───────────────────────────────────────────────────

def test_a_docstring_naming_the_gate_does_not_count_as_asking(module_dir):
    rows = _by_key(module_dir)
    assert rows["POST /prose"]["asks"] is False, (
        "a route whose docstring explains which gate it asks read as gated — the hole the disarm "
        "test found in this control on 2026-11-29")
    assert rows["POST /prose"]["gates"] == (), "a commented-out call is not a call either"


def test_positive_control_a_route_that_really_calls_the_gate_does_count(module_dir):
    """Without this, stripping too much would make EVERY route read ungated and the test above
    would pass for the wrong reason."""
    assert _by_key(module_dir)["POST /asks"]["asks"] is True


# ── the excuse grammar ────────────────────────────────────────────────────────────────────────────

def test_the_two_questions_are_not_the_same_question(module_dir, tmp_path):
    """`has_dependency` is the VOCABULARY-FREE "could this route ask at all", which is what the
    platform sweep counts and pins. `asks` is the MODULE'S OWN judgement and needs its own words.

    So a route that resolves its caller through `Depends(...)` is not blind — the sweep does not
    count it — but it still reads as not-asking until the module names that dependency in its
    vocabulary. That is the required-argument rule doing its job, not a miss: a module that has not
    said which of its dependencies is a gate must not be answered with another module's list."""
    rows = _by_key(module_dir)
    assert rows["POST /depends"]["has_dependency"] is True
    assert rows["POST /depends"]["asks"] is False
    named = {r["key"]: r for r in ra.classify_routes(module_dir, gates=("_require_buyer",),
                                                    secret_gates=("Depends",))}
    assert named["POST /depends"]["asks"] is True, "naming it in the vocabulary is how a module asks"


def test_an_excused_write_is_excused_only_by_name(module_dir):
    rows = list(_by_key(module_dir).values())
    assert [r["key"] for r in ra.ungated_writes(rows)] == [
        "POST /blind", "POST /depends", "POST /prose"]
    assert [r["key"] for r in ra.ungated_writes(rows, {"POST /blind": "a reason"})] == [
        "POST /depends", "POST /prose"]


def test_the_strict_answer_is_what_a_module_passing_nothing_still_gets(module_dir):
    """storeops and storevisit were built on `ungated_writes(rows)` with no excuse map; adding the
    optional argument must not quietly loosen what they are told."""
    rows = list(_by_key(module_dir).values())
    assert ra.ungated_writes(rows) == ra.ungated_writes(rows, None) == ra.ungated_writes(rows, {})


def test_reads_still_require_their_excuse_map(module_dir):
    rows = list(_by_key(module_dir).values())
    with pytest.raises(ValueError):
        ra.ungated_reads(rows, None)
    assert [r["key"] for r in ra.ungated_reads(rows, {})] == ["GET /read"]
