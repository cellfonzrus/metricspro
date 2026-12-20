"""§POS-25 — a cashier who types a product's NUMBER must get that product.

The defect this reproduces, measured on production 2026-12-19: `GET /pos/products` matched a search
against `short_name`, `full_name` and `upc` and **never against `product_code`**, so the number the
catalog prints on every product was the one thing a till could not search by. Typing `1212` in
Cellfonz R Us returned SIM cards whose ICCID is printed inside their name
(`BM ATT DOP SIM - SIM Card # 890141073346627121 40`) — 62 of them match "121" that way — and never
the product actually coded 1212.

The one home is `app/modules/pos/product_filters` (the same module every POS product search already
dereferences). These tests are DB-free: `code_digits`, `code_terms` and `rank` are pure.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from app.modules.pos import product_filters as pf      # noqa: E402


# ── what counts as "the cashier typed a number" ──────────────────────────────────────────────────

def test_a_plain_number_is_a_code():
    assert pf.code_digits("1212") == "1212"


def test_surrounding_space_is_not_part_of_the_number():
    assert pf.code_digits("  1212  ") == "1212"


def test_a_word_is_not_a_code():
    assert pf.code_digits("Phone bundle") == ""


def test_a_number_inside_a_word_is_not_a_code():
    assert pf.code_digits("SIM 1212") == ""


def test_a_blank_search_is_not_a_code():
    assert pf.code_digits("") == ""
    assert pf.code_digits("   ") == ""
    assert pf.code_digits(None) == ""


def test_a_leading_zero_is_not_a_code_because_none_is_stored_that_way():
    # product_code is a bigint; 0121 is not how any row holds it, and treating it as 121 would
    # silently answer a question nobody asked.
    assert pf.code_digits("0121") == ""
    assert pf.code_digits("0") == ""


def test_a_number_too_long_to_be_a_code_is_not_one():
    # An ICCID or an IMEI typed into the box is a barcode, not a catalog number: it must keep
    # matching names and UPCs and must not become a code range sweep.
    assert pf.code_digits("1" * (pf.CODE_SEARCH_MAX_DIGITS + 1)) == ""
    assert pf.code_digits("89014107334662712140") == ""


def test_non_ascii_digits_are_not_a_code():
    # "١٢١".isdigit() is True in Python and int() accepts it, but the value cannot go into a filter.
    assert pf.code_digits("\u0661\u0662\u0661") == ""


# ── the filter terms ─────────────────────────────────────────────────────────────────────────────

def test_the_exact_code_is_the_first_term():
    assert pf.code_terms("1212")[0] == "product_code.eq.1212"


def test_the_terms_cover_every_code_that_begins_with_what_was_typed():
    terms = pf.code_terms("121")
    assert "product_code.eq.121" in terms
    assert "and(product_code.gte.1210,product_code.lte.1219)" in terms
    assert "and(product_code.gte.12100,product_code.lte.12199)" in terms


def test_a_non_numeric_search_adds_no_code_term():
    assert pf.code_terms("Phone bundle") == ()


def test_the_search_clause_still_matches_name_and_upc():
    clause = pf.search_clause("1212")
    assert "short_name.ilike.%1212%" in clause
    assert "full_name.ilike.%1212%" in clause
    assert "upc.ilike.%1212%" in clause


def test_the_search_clause_asks_about_the_code():
    assert "product_code.eq.1212" in pf.search_clause("1212")


def test_a_blank_search_still_has_no_clause():
    assert pf.search_clause("") is None
    assert pf.search_clause("   ") is None


# ── the order a till sees ────────────────────────────────────────────────────────────────────────

def _p(code, name):
    return {"product_code": code, "short_name": name}


def test_the_exact_code_comes_first_however_the_rows_arrived():
    rows = [_p(7863, "BM ATT DOP SIM - SIM Card # 890141073346627121 40"),
            _p(1212, "Phone bundle"),
            _p(3445, "BM TMO DOP SIM v3 - SIM Card # 8901240144766121765F")]
    assert pf.rank(rows, "1212")[0]["short_name"] == "Phone bundle"


def test_a_partial_number_puts_the_shortest_completion_first():
    rows = [_p(12199, "noise"), _p(1219, "closer"), _p(121, "exact"), _p(1212, "Phone bundle")]
    assert [r["product_code"] for r in pf.rank(rows, "121")] == [121, 1212, 1219, 12199]


def test_name_matches_follow_the_code_matches_in_the_order_they_arrived():
    rows = [_p(7863, "SIM 121 a"), _p(7799, "SIM 121 b"), _p(1212, "Phone bundle")]
    assert [r["product_code"] for r in pf.rank(rows, "121")] == [1212, 7863, 7799]


def test_a_word_search_leaves_the_order_exactly_as_it_came():
    rows = [_p(7863, "b"), _p(1212, "a")]
    assert pf.rank(rows, "bundle") == rows


def test_ranking_never_drops_or_duplicates_a_row():
    rows = [_p(c, f"p{c}") for c in (121, 1212, 1219, 12100, 7863, 3445)]
    out = pf.rank(rows, "121")
    assert len(out) == len(rows)
    assert {id(r) for r in out} == {id(r) for r in rows}


def test_a_row_with_no_code_is_never_mistaken_for_a_match():
    rows = [{"product_code": None, "short_name": "no code"}, _p(1212, "Phone bundle")]
    assert pf.rank(rows, "1212")[0]["short_name"] == "Phone bundle"
