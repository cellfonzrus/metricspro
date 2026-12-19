"""§CORE-103 — A PICKER OFFERS ONLY WHAT THE CALLER'S BOUND ALREADY REACHES.

OWNER REPORT 2026-12-19: *"The sales rep on boost are able to see correct action plans and daily
goals I checked suanny and Soumya they were able tonsee all stores and not there targets or action
plan, check and fix"*.

Measured on production the same day by running the real resolvers: a self-scoped Boost rep's ROWS
were correctly narrowed (5 stores for one rep, 1 for the other) while the STORE and MARKET pick-lists
beside them carried all 29 house stores and all 4 markets. The rep pick-list had already been
narrowed through its own one home a month earlier (§COMMCALC-121's own security pass); its siblings
were left wide — one dimension fixed and the others not, which is the same defect wearing a hat
(owner directive 2026-09-20).

These prove the PURE fold. Red before `app/core/offerable_options.py` existed.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from app.core import offerable_options as OO  # noqa: E402

STORES = [
    {"store": "3565 Broadway", "market": "NYC", "also_known_as": ["B-3565"]},
    {"store": "4712 White Plains Rd", "market": "NYC", "also_known_as": ["B-4712"]},
    {"store": "1 S 60th Street", "market": "PA", "also_known_as": ["B-60TH"]},
    {"store": "B-2701", "market": "NJ", "also_known_as": []},
]


# ── A1: an UNBOUNDED caller is offered everything, byte-identically ──────────────────────────────
def test_an_unbounded_caller_is_offered_every_option():
    assert OO.offerable_store_options(STORES, None) == STORES
    assert OO.offerable_market_options(["LI", "NJ", "NYC", "PA"], STORES, None) == [
        "LI", "NJ", "NYC", "PA"]
    assert OO.offerable_person_options([{"id": "A"}, {"id": "B"}], None) == [{"id": "A"}, {"id": "B"}]


# ── A2: THE DEFECT. A bound that reaches one store offers one store ──────────────────────────────
def test_a_bound_that_reaches_one_store_offers_one_store():
    kept = OO.offerable_store_options(STORES, {"B-4712"})
    assert [o["store"] for o in kept] == ["4712 White Plains Rd"]


# ── A3: any SPELLING of a store binds it — the bound carries codes AND addresses ─────────────────
def test_any_spelling_of_a_store_binds_it():
    by_address = OO.offerable_store_options(STORES, {"3565 BROADWAY"})
    by_code = OO.offerable_store_options(STORES, {"B-3565"})
    assert [o["store"] for o in by_address] == [o["store"] for o in by_code] == ["3565 Broadway"]


# ── A4: an EMPTY bound is exhaustive and offers NOTHING — never a truthiness test ────────────────
#      (the pair-shaped trap of [[bound-and-filter-are-two-facts]]: an empty set is falsy, and
#       `if bound:` reads "you may see nothing" as "nothing was asked".)
def test_an_empty_bound_offers_nothing():
    assert OO.offerable_store_options(STORES, set()) == []
    assert OO.offerable_market_options(["NYC"], [], set()) == []
    assert OO.offerable_person_options([{"id": "A"}], set()) == []


# ── A5: a market is offered only when a store the caller may see carries it ──────────────────────
def test_markets_follow_the_stores_that_survived():
    kept = OO.offerable_store_options(STORES, {"B-4712", "B-2701"})
    assert OO.offerable_market_options(["LI", "NJ", "NYC", "PA"], kept, {"B-4712", "B-2701"}) == [
        "NJ", "NYC"]


# ── A6: a market the canonical vocabulary does not spell is still not invented ───────────────────
def test_a_market_no_kept_store_carries_is_not_offered():
    kept = OO.offerable_store_options(STORES, {"B-60TH"})
    assert OO.offerable_market_options(["LI", "NJ", "NYC", "PA"], kept, {"B-60TH"}) == ["PA"]


# ── A7: people are narrowed by the names the caller may read, case-folded ───────────────────────
#      Trimmed and case-folded, NOT word-order: the allowed set is built from the same rows the
#      options are, so both sides carry one spelling. `person_identity` owns the other question.
def test_people_are_narrowed_by_case_folded_name():
    opts = [{"id": "Suanny Hidalgo"}, {"id": "Sumay Tasnim"}, {"id": "Nafisha Alam"}]
    kept = OO.offerable_person_options(opts, {"suanny hidalgo"})
    assert [o["id"] for o in kept] == ["Suanny Hidalgo"]


# ── A8: NOTHING RAISES. A junk option row narrows away; it never 500s a page ─────────────────────
def test_nothing_raises_on_junk_rows():
    assert OO.offerable_store_options([{}, {"store": ""}, None], {"B-1"}) == []
    assert OO.offerable_market_options([None, "", "NYC"], STORES, None) == ["NYC"]
    assert OO.offerable_person_options([{}, None, {"id": ""}], {"x"}) == []
