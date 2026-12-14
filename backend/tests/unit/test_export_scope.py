"""AN EXPORTED FILE MUST SAY WHICH FILTERS PRODUCED IT — the server's half (index §CORE-84).

THE REPORTED DEFECT, 2026-12-14. The owner exported Executive MTD for December 2026 twice, one
minute apart, and read the two files as one report contradicting itself: 16 stores / 466 activations
/ $111,089.06 against 1 store / 4 activations / $656.84. Both files were CORRECT — the first was
filtered to markets NYC + NJ + LI, the second to store '1115 Liberty Ave' AND rep 'Mehmood, Kashif',
and both were reproduced to the cent by running `_exec_mtd` against production. The only thing an
export says about itself is ``Exported by <who> • <when> • MetricsPro``, so two runs under different
filters are indistinguishable from a report that changes its mind.

WHY THE SENTENCE IS BUILT HERE AND NOT IN THE BROWSER. The watermark is already server-derived on
purpose (the caller does not get to decide who it says exported the file), and the scope is now part
of the same claim: it is recorded on the audited `core.export_event` row and printed from the SAME
value. A browser-built footer would be a second copy of the fact, which is the divergence the house
rules forbid.

THE THREE STATES, and the distinction the 2026-10-30 directive turns on:
  * a list of filters  -> the file was narrowed, and says how;
  * an EMPTY list      -> the surface declared its filters and none were active ("everything");
  * NOT DECLARED       -> the surface does not report its filters, and the file says THAT rather
                          than implying "everything". Nothing declared means nothing identified.
"""
import pytest

from app.core import export_scope


# ── THE TWO REPORTED FILES ────────────────────────────────────────────────────────────────────────
def test_names_the_markets_that_produced_the_16_store_file():
    s = export_scope.sentence([{"label": "Markets", "values": ["NYC", "NJ", "LI"]}])
    assert s == "Filters: Markets = NYC, NJ, LI"


def test_names_both_filters_that_produced_the_1_store_file():
    s = export_scope.sentence([
        {"label": "Stores", "values": ["1115 Liberty Ave"]},
        {"label": "People", "values": ["Mehmood, Kashif"]},
    ])
    assert s == "Filters: Stores = 1115 Liberty Ave · People = Mehmood, Kashif"


def test_the_two_reported_files_are_tellable_apart():
    a = export_scope.sentence([{"label": "Markets", "values": ["NYC", "NJ", "LI"]}])
    b = export_scope.sentence([
        {"label": "Stores", "values": ["1115 Liberty Ave"]},
        {"label": "People", "values": ["Mehmood, Kashif"]},
    ])
    assert a != b


# ── THE THREE STATES ──────────────────────────────────────────────────────────────────────────────
def test_an_empty_list_says_no_filters_rather_than_saying_nothing():
    # The report over everything. A blank here would be read as the undeclared case below.
    assert export_scope.sentence([]) == "Filters: none (all rows in scope)"


def test_an_undeclared_scope_says_so_and_never_implies_everything():
    # A surface that has not been wired yet must not have "no filters" put in its mouth: that is the
    # plausible-looking answer, and it is how this class of defect hides.
    assert export_scope.sentence(None) == "Filters: not recorded by this report"


def test_undeclared_and_empty_are_different_sentences():
    assert export_scope.sentence(None) != export_scope.sentence([])


# ── WHAT A CALLER MAY SEND. The browser is not trusted with the shape. ─────────────────────────────
def test_a_label_with_no_values_is_dropped_rather_than_printed_bare():
    assert export_scope.sentence([{"label": "Stores", "values": []}]) == "Filters: none (all rows in scope)"


def test_blank_and_non_string_values_are_dropped():
    s = export_scope.sentence([{"label": "Stores", "values": ["  ", None, "B-1115", 7]}])
    assert s == "Filters: Stores = B-1115, 7"


def test_a_long_pick_is_counted_rather_than_listed_to_the_end():
    # A 40-store pick would run the footer off the page. The COUNT still tells two runs apart, which
    # is what the footer is for, and the audited row keeps the full list.
    vals = [f"Store {i}" for i in range(1, 13)]
    s = export_scope.sentence([{"label": "Stores", "values": vals}])
    assert s.startswith("Filters: Stores = Store 1, Store 2, Store 3, Store 4, Store 5, Store 6, ")
    assert s.endswith("and 6 more (12 total)")


def test_a_hostile_label_cannot_forge_a_second_watermark_field():
    # The label arrives from the browser. The separators the sentence is built from (· and =) are
    # stripped out of both labels and values so a caller cannot inject a field that reads as ours.
    s = export_scope.sentence([{"label": "Stores · Exported by", "values": ["a = b · c"]}])
    assert "Exported by" in s                 # the text survives...
    assert s.count("·") == 0                  # ...but it can no longer punctuate like a field
    assert s.count("=") == 1                  # exactly one: this item's own


def test_the_sentence_is_bounded():
    s = export_scope.sentence([{"label": "L" * 500, "values": ["V" * 500] * 20}])
    assert len(s) <= export_scope.MAX_SENTENCE


@pytest.mark.parametrize("junk", ["a string", 42, {"label": "x"}, [1, 2, 3], [{"values": ["x"]}],
                                  [{"label": "", "values": ["x"]}], [None]])
def test_junk_never_raises_and_never_claims_a_filter(junk):
    # An export must not be lost over its own footer, and a malformed scope must not be allowed to
    # read as "no filters" either — it is exactly as unrecorded as a scope nobody sent.
    out = export_scope.sentence(junk)
    assert isinstance(out, str) and out
    assert out == "Filters: not recorded by this report"


# ── THE STORED FORM. The audited row keeps the whole pick, not the abbreviated sentence. ──────────
def test_the_stored_scope_keeps_every_value_even_when_the_sentence_abbreviates():
    vals = [f"Store {i}" for i in range(1, 13)]
    stored = export_scope.normalize([{"label": "Stores", "values": vals}])
    assert stored == [{"label": "Stores", "values": vals}]
    assert len(stored[0]["values"]) == 12


def test_normalize_tells_the_three_states_apart_for_the_audit_row():
    assert export_scope.normalize(None) is None          # not declared
    assert export_scope.normalize([]) == []              # declared, nothing active
    assert export_scope.normalize("junk") is None        # unusable == not declared


def test_normalize_does_not_mutate_what_it_was_given():
    given = [{"label": "Stores", "values": ["B-1115"]}]
    before = repr(given)
    export_scope.normalize(given)
    assert repr(given) == before
