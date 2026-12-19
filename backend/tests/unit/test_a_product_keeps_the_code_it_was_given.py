"""Unit (§POS-22): a caller may NAME a product's code, and the rules that judge the one they named.

OWNER ASK 2026-12-19: *"create a new item 1212 with description as phone bundle"* — which nothing
could do, because `product_code` was not a writable field and the database numbered every product
from a shared identity sequence.

Three facts decide a named code, and each is pinned here DB-free:

  · blank is not an error — it means *let the catalog number this one*, the behaviour every create
    had before this module existed;
  · a code already in THIS tenant's catalog is refused, and the refusal names what holds it;
  · a code ABOVE the ceiling (the highest code any tenant holds — the point the shared identity has
    already passed) is refused, because the auto-numbering would land on it later, in this tenant or
    another one, as a unique-violation on an unrelated create.

And one that decides an EDIT: a product keeps the code it was created with.
"""
import pytest

from app.modules.pos import product_code as pc


# ── blank means "number it for me" ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("blank", [None, "", "   "])
def test_a_blank_code_is_not_an_error(blank):
    code, refusal = pc.clean(blank)
    assert code is None
    assert refusal is None, "a blank code must keep the old auto-numbering, silently"


def test_a_blank_code_passes_the_judge_untouched():
    assert pc.judge(None, ceiling=8473, holder="anything") is None


# ── what is and is not a code ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("value,expected", [(1212, 1212), ("1212", 1212), (" 1212 ", 1212),
                                            (1212.0, 1212)])
def test_a_whole_number_is_read_as_itself(value, expected):
    code, refusal = pc.clean(value)
    assert (code, refusal) == (expected, None)


@pytest.mark.parametrize("value", ["abc", "12.5", 12.5, 0, -3, "0", "-1", True, False, [], {}])
def test_anything_that_is_not_a_counting_number_is_refused_in_words(value):
    code, refusal = pc.clean(value)
    assert code is None
    assert refusal and "whole number" in refusal
    assert "blank" in refusal, "a refusal must say what to do instead"


# ── the three states of a named code ──────────────────────────────────────────────────────────────
def test_a_free_code_below_the_ceiling_is_allowed():
    assert pc.judge(1212, ceiling=8473, holder=None) is None


def test_the_ceiling_itself_is_allowed():
    """The highest code in use has been passed by the sequence, so it is the last safe code."""
    assert pc.judge(8473, ceiling=8473, holder=None) is None


def test_a_taken_code_is_refused_and_names_what_holds_it():
    refusal = pc.judge(1212, ceiling=8473, holder="Phone bundle")
    assert refusal and "1212" in refusal and "Phone bundle" in refusal


def test_a_code_above_the_ceiling_is_refused_because_the_sequence_will_reach_it():
    refusal = pc.judge(9000, ceiling=8473, holder=None)
    assert refusal and "8473" in refusal
    assert "collide" in refusal


def test_an_empty_catalog_says_so_rather_than_guessing():
    """Nothing declared means nothing identified, and the surface says so (owner 2026-10-30) — an
    empty catalog cannot prove the auto-numbering has passed any code."""
    refusal = pc.judge(1212, ceiling=None, holder=None)
    assert refusal and "no products yet" in refusal


def test_taken_beats_above_the_ceiling():
    """Both wrong at once reports the one the caller can act on."""
    refusal = pc.judge(9000, ceiling=8473, holder="Something")
    assert "Something" in refusal


# ── an edit may not move a code ───────────────────────────────────────────────────────────────────
def test_an_edit_that_round_trips_the_same_code_is_a_no_op():
    assert pc.renumber_refusal(1212, 1212) is None
    assert pc.renumber_refusal(1212, "1212") is None
    assert pc.renumber_refusal(None, 1212) is None


def test_an_edit_that_moves_the_code_is_refused_and_says_what_to_do():
    refusal = pc.renumber_refusal(1300, 1212)
    assert refusal and "1212" in refusal and "1300" in refusal
    assert "Create a new product" in refusal


# ── the database wrapper dereferences the pure rules, it does not restate them ────────────────────
class _Rows:
    def __init__(self, rows):
        self.rows, self.filters = rows, []
        self.order_by, self.descending, self.cap = None, False, None

    def select(self, *_a, **_k):
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def order(self, column, **kw):
        self.order_by, self.descending = column, bool(kw.get("desc"))
        return self

    def limit(self, n):
        self.cap = n
        return self

    def execute(self):
        from types import SimpleNamespace
        rows = [r for r in self.rows
                if all(str(r.get(c)) == str(v) for c, v in self.filters)]
        if self.order_by:
            rows = sorted(rows, key=lambda r: r.get(self.order_by) or 0, reverse=self.descending)
        if self.cap is not None:
            rows = rows[:self.cap]
        return SimpleNamespace(data=rows)


class _Client:
    def __init__(self, rows):
        self.rows = rows

    def schema(self, _name):
        return self

    def table(self, _name):
        return _Rows(self.rows)


ORG = "00000000-0000-0000-0000-000000000001"
CATALOG = [{"org_id": ORG, "product_code": 8473, "short_name": "Top of the catalog"},
           {"org_id": ORG, "product_code": 3721, "short_name": "Bundle 1"}]


def test_resolve_reads_the_ceiling_across_every_tenant():
    """The identity is global, so this tenant's own maximum answers nothing."""
    other = [{"org_id": "f4f1c16e-2acf-4221-854a-c29a605754a7", "product_code": 9999,
              "short_name": "Another tenant's"}]
    assert pc.ceiling(_Client(CATALOG + other)) == 9999


def test_resolve_allows_a_free_code_and_refuses_a_taken_one():
    client = _Client(CATALOG)
    assert pc.resolve(client, ORG, 1212) == (1212, None)
    code, refusal = pc.resolve(client, ORG, 3721)
    assert code == 3721 and refusal and "Bundle 1" in refusal


def test_resolve_refuses_junk_before_it_reads_anything():
    code, refusal = pc.resolve(_Client([]), ORG, "not a code")
    assert code is None and refusal and "whole number" in refusal
