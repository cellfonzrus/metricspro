"""Unit: may this caller see THIS store's POS record (index §POS-21).

THE CLASS these pin. POS already resolved the caller's reporting span and dropped rows outside it —
in the COLLECTION reads only. `GET /pos/sales` applied the bound; `GET /pos/sales/{sale_id}`
answered from the id alone. A bound wired into the list and not into the record is not a bound.

These tests are about the ANSWER, DB-free. The wiring — whether each endpoint actually asks — is
`tests/integration/test_pos_record_store_bound_endpoint.py` and the lock
`harness_pos_store_bound.py`, because the rule was never missing from anybody's head: it was
missing from the record read.
"""
import pytest

from app.modules.pos import store_bound as sbnd


# ── §A. the record verdict ───────────────────────────────────────────────────────────────────────
def test_A1_an_unrestricted_caller_may_read_any_record():
    v = sbnd.record_verdict(None, {"store_code": "B-2001"}, null_store=sbnd.NULL_REFUSE)
    assert v["allowed"] is True and v["basis"] == sbnd.BASIS_UNRESTRICTED


def test_A2_a_record_at_a_store_in_the_span_is_allowed():
    v = sbnd.record_verdict({"B-1598"}, {"store_code": "B-1598"}, null_store=sbnd.NULL_REFUSE)
    assert v["allowed"] is True and v["basis"] == sbnd.BASIS_IN_SPAN


def test_A3_a_record_at_another_store_is_REFUSED():
    """The measured hole: a one-store cashier typing another store's sale id."""
    v = sbnd.record_verdict({"B-1598"}, {"store_code": "B-2001"}, null_store=sbnd.NULL_REFUSE)
    assert v["allowed"] is False and v["basis"] == sbnd.BASIS_OUTSIDE
    assert v["store"] == "B-2001"


def test_A4_the_span_matches_a_store_ADDRESS_too_because_that_is_what_a_keyset_holds():
    """`scope_keyset` widens codes to codes AND addresses; a record whose store field holds the
    address must still match, or the bound refuses the caller their own store."""
    v = sbnd.record_verdict({"B-1598", "88 UTICA AVE"}, {"store_code": "88 Utica Ave"},
                            null_store=sbnd.NULL_REFUSE)
    assert v["allowed"] is True


def test_A5_case_and_padding_never_decide_access():
    v = sbnd.record_verdict({"B-1598"}, {"store_code": "  b-1598 "}, null_store=sbnd.NULL_REFUSE)
    assert v["allowed"] is True, "a bound that fails on capitalisation is not a bound"


def test_A6_a_missing_row_is_refused_and_never_treated_as_unbounded():
    for row in (None, {}, {"store_code": None}):
        v = sbnd.record_verdict({"B-1598"}, row, null_store=sbnd.NULL_REFUSE)
        assert v["allowed"] is False, row


# ── §B. the NULL store is a stated POLICY, never a default ───────────────────────────────────────
def test_B1_the_null_policy_must_be_STATED():
    """A caller that has not decided what a store-less record means must not be able to answer.
    4,603 of the live sales carry no store_code, so this choice is the lockout risk itself."""
    with pytest.raises(TypeError):
        sbnd.record_verdict({"B-1598"}, {"store_code": None})


def test_B2_an_unknown_null_policy_is_refused_not_guessed():
    with pytest.raises(ValueError):
        sbnd.record_verdict({"B-1598"}, {"store_code": None}, null_store="maybe")


def test_B3_null_allow_lets_a_store_less_record_through_and_SAYS_so():
    v = sbnd.record_verdict({"B-1598"}, {"store_code": None}, null_store=sbnd.NULL_ALLOW)
    assert v["allowed"] is True and v["basis"] == sbnd.BASIS_NO_STORE
    assert v["store"] == ""


def test_B4_null_allow_still_refuses_a_record_that_NAMES_another_store():
    v = sbnd.record_verdict({"B-1598"}, {"store_code": "B-2001"}, null_store=sbnd.NULL_ALLOW)
    assert v["allowed"] is False


# ── §C. the collection read is the SAME answer, applied row by row ───────────────────────────────
def test_C1_rows_in_span_keeps_exactly_the_rows_the_record_verdict_allows():
    rows = [{"store_code": "B-1598"}, {"store_code": "B-2001"}, {"store_code": None}]
    kept = sbnd.rows_in_span(rows, {"B-1598"}, null_store=sbnd.NULL_REFUSE)
    assert kept == [{"store_code": "B-1598"}]
    for r in rows:
        assert (r in kept) is sbnd.record_verdict({"B-1598"}, r,
                                                  null_store=sbnd.NULL_REFUSE)["allowed"]


def test_C2_an_unrestricted_caller_gets_every_row_unchanged():
    rows = [{"store_code": "B-1598"}, {"store_code": None}]
    assert sbnd.rows_in_span(rows, None, null_store=sbnd.NULL_REFUSE) == rows


def test_C3_the_field_the_store_lives_in_is_an_argument():
    rows = [{"from_store": "B-1598"}, {"from_store": "B-2001"}]
    assert sbnd.rows_in_span(rows, {"B-1598"}, field="from_store",
                             null_store=sbnd.NULL_REFUSE) == [{"from_store": "B-1598"}]


# ── §D. one refusal, written once ────────────────────────────────────────────────────────────────
def test_D1_the_refusal_is_a_sentence_and_names_no_store():
    """Two screens must not word one refusal differently, and a refusal that echoes the store code
    back confirms to the asker that the record exists."""
    assert isinstance(sbnd.REFUSAL, str) and len(sbnd.REFUSAL.split()) >= 4
    assert "{" not in sbnd.REFUSAL and "%s" not in sbnd.REFUSAL


def test_D2_the_verdict_carries_the_refusal_only_when_it_refuses():
    ok = sbnd.record_verdict(None, {"store_code": "B-1"}, null_store=sbnd.NULL_REFUSE)
    no = sbnd.record_verdict({"B-9"}, {"store_code": "B-1"}, null_store=sbnd.NULL_REFUSE)
    assert ok["refusal"] == "" and no["refusal"] == sbnd.REFUSAL


# ── §E. purity — this file decides, it never reads ───────────────────────────────────────────────
def test_E1_the_one_home_touches_no_database_and_no_http():
    """Read the CODE, never the prose. A purity check that greps raw source is satisfied — or
    tripped — by a docstring that merely NAMES what it forbids; this header names all of them."""
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(sbnd))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.add(getattr(node, "module", "") or "")
            names.update(a.name for a in node.names)
    for forbidden in ("get_supabase", "sb", "table", "HTTPException", "requests", "Header",
                      "app.core.database", "httpx", "urllib"):
        assert forbidden not in names, forbidden


def test_E2_the_purity_check_can_go_RED():
    """The negative control §E1 needs: planting a database call in a stand-in is caught, so a green
    §E1 is a measurement and not an empty sweep."""
    import ast
    tree = ast.parse("def f():\n    return get_supabase().table('pos.sales')\n")
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert "get_supabase" in names


# ── §F. a record that names more than one store ──────────────────────────────────────────────────
FIELDS = ("from_store_code", "to_store_code")


def test_F1_a_transfer_is_visible_to_a_caller_who_holds_EITHER_end():
    row = {"from_store_code": "B-1598", "to_store_code": "B-2001"}
    for held in ({"B-1598"}, {"B-2001"}):
        v = sbnd.record_verdict_any(held, row, FIELDS, null_store=sbnd.NULL_REFUSE)
        assert v["allowed"] is True, held


def test_F2_a_transfer_between_two_stores_the_caller_holds_NEITHER_of_is_refused():
    row = {"from_store_code": "B-1598", "to_store_code": "B-2001"}
    v = sbnd.record_verdict_any({"B-9999"}, row, FIELDS, null_store=sbnd.NULL_REFUSE)
    assert v["allowed"] is False and v["refusal"] == sbnd.REFUSAL


def test_F3_an_unrestricted_caller_reads_it_whatever_it_names():
    assert sbnd.record_verdict_any(None, {}, FIELDS, null_store=sbnd.NULL_REFUSE)["allowed"] is True


def test_F4_a_record_naming_no_store_at_all_falls_to_the_STATED_policy():
    row = {"from_store_code": "", "to_store_code": None}
    assert sbnd.record_verdict_any({"B-1"}, row, FIELDS,
                                   null_store=sbnd.NULL_REFUSE)["allowed"] is False
    assert sbnd.record_verdict_any({"B-1"}, row, FIELDS,
                                   null_store=sbnd.NULL_ALLOW)["allowed"] is True


def test_F5_the_multi_field_form_cannot_answer_without_a_stated_policy():
    with pytest.raises(TypeError):
        sbnd.record_verdict_any({"B-1"}, {"from_store_code": "B-1"}, FIELDS)
