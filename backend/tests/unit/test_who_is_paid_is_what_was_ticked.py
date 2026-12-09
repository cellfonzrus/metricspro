"""Unit: the one home for "who is being paid in this pay period" (index §STOREOPS-18).

OWNER REPORT 2026-12-09: the payroll PDF printed everybody in the system, the email to the payroll
company sent nobody, and neither population was the one that had been ticked. These tests are about
the DECISION only — `payroll_dispatch_set` is pure, so each tenant's shape can be stated as data.

★ marks the cross-tenant claims: every tenant's shape produces ITS answer, and one tenant's rows or
ids can never reach another tenant's answer.
"""
import pytest

from app.modules.storeops import payroll_dispatch_set as ds


def row(eid, name="Someone", store="S-1", payable=True, hours=8.0, pay=136.0):
    return {"employee_id": eid, "name": name, "store": store, "payable": payable,
            "held": not payable, "hours_effective": hours, "pay_effective": pay}


def route(email, label=None, why=None):
    return {"email": email, "label": label, "why": why}


BOARD = [row("E1", "Ada"), row("E2", "Ben"), row("E3", "Cass", payable=False)]
ROUTED = {e: route("payroll@payer.test", "A Payer") for e in ("E1", "E2", "E3")}


# ── the selection IS the population ─────────────────────────────────────────────────────────────
def test_the_ticked_rows_are_the_only_rows_being_paid():
    out = ds.build(BOARD, selection=["E2"], visible=None, routing=ROUTED)
    assert [r["employee_id"] for r in out["included"]] == ["E2"]
    assert out["selection_mode"] == ds.SELECTION_CHECKED


def test_nothing_ticked_means_every_approved_row_and_the_mode_says_so():
    out = ds.build(BOARD, selection=[], visible=None, routing=ROUTED)
    assert [r["employee_id"] for r in out["included"]] == ["E1", "E2"]
    assert out["selection_mode"] == ds.SELECTION_ALL_PAYABLE


def test_every_row_left_out_is_named_with_a_reason_and_words():
    out = ds.build(BOARD, selection=["E2"], visible=None, routing=ROUTED)
    left = {x["employee_id"]: x for x in out["excluded"]}
    assert set(left) == {"E1", "E3"}
    assert all(x["reason"] in ds.REASON_WORDS and x["why"] for x in left.values())


def test_the_first_gate_a_row_fails_is_the_reason_reported():
    out = ds.build(BOARD, selection=["E1"], visible=None, routing=ROUTED)
    assert {x["employee_id"]: x["reason"] for x in out["excluded"]} == {
        "E2": ds.NOT_SELECTED, "E3": ds.NOT_SELECTED}
    out = ds.build(BOARD, selection=[], visible=None, routing=ROUTED)
    assert {x["employee_id"]: x["reason"] for x in out["excluded"]} == {"E3": ds.NOT_PAYABLE}


def test_a_row_filtered_off_the_screen_is_excluded_by_name_not_dropped():
    out = ds.build(BOARD, selection=[], visible=["E1"], routing=ROUTED)
    assert [r["employee_id"] for r in out["included"]] == ["E1"]
    assert {x["reason"] for x in out["excluded"]} == {ds.NOT_ON_SCREEN}


def test_a_tick_for_somebody_not_on_this_board_is_reported():
    out = ds.build(BOARD, selection=["E1", "GHOST"], visible=None, routing=ROUTED)
    assert ("GHOST", ds.NOT_ON_BOARD) in [(x["employee_id"], x["reason"]) for x in out["excluded"]]


# ── an empty population is an answer, never a silent zero ───────────────────────────────────────
def test_nothing_payable_says_nobody_is_being_paid_and_why():
    out = ds.build([row("E1", payable=False), row("E2", payable=False)],
                   selection=[], visible=None, routing=ROUTED)
    assert out["included_empty"] is True and out["included_count"] == 0
    assert "Nobody is being paid" in out["summary"]
    assert "not approved yet" in out["summary"]


def test_an_empty_period_is_not_an_exception():
    out = ds.build([], selection=[], visible=None, routing={})
    assert out["included_empty"] and "no rows in it" in out["summary"]


def test_a_population_that_exists_never_reads_as_nobody():
    out = ds.build(BOARD, selection=[], visible=None, routing=ROUTED)
    assert "Nobody" not in out["summary"] and out["summary"].startswith("2 employee(s)")


# ── the caller must bring its own facts ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("missing", ["selection", "visible", "routing"])
def test_a_caller_that_has_not_asked_the_board_cannot_answer(missing):
    kw = {"selection": [], "visible": None, "routing": ROUTED}
    kw.pop(missing)
    with pytest.raises(TypeError):
        ds.build(BOARD, **kw)


def test_the_three_facts_cannot_be_passed_positionally():
    with pytest.raises(TypeError):
        ds.build(BOARD, [], None, ROUTED)


# ── routing: a row nobody can be paid through says so ───────────────────────────────────────────
def test_a_row_with_no_recipient_is_unroutable_in_the_callers_own_words():
    out = ds.build([row("E1")], selection=[], visible=None,
                   routing={"E1": route(None, None, "this company has no default payer")})
    assert [(x["reason"], x["why"]) for x in out["excluded"]] == [
        (ds.UNROUTABLE, "this company has no default payer")]
    assert out["included_empty"] and "nobody to send it to" in out["summary"]


def test_a_row_the_routing_map_never_mentions_is_unroutable_not_included():
    out = ds.build([row("E1")], selection=[], visible=None, routing={})
    assert out["included_empty"] and out["excluded"][0]["reason"] == ds.UNROUTABLE


def test_two_recipients_are_two_statements_never_blended():
    out = ds.build([row("E1"), row("E2")], selection=[], visible=None,
                   routing={"E1": route("a@p.test", "A"), "E2": route("b@p.test", "B")})
    assert [(g["to"], g["employees"]) for g in out["groups"]] == [("a@p.test", 1), ("b@p.test", 1)]


def test_withheld_pay_is_none_not_a_measured_looking_zero():
    stripped = [{k: v for k, v in row("E1").items() if k != "pay_effective"}]
    out = ds.build(stripped, selection=[], visible=None, routing=ROUTED)
    assert out["groups"][0]["pay"] is None and out["groups"][0]["hours"] == 8.0


# ── ★ cross-tenant: four live shapes, each measured against its own declarations ─────────────────
TENANT_SHAPES = {
    "default payer, period approved": (
        [row("A1", "Ada", "B-1")], {"A1": route("payroll@one.test", "Accounting")},
        ["A1"], set()),
    "default payer, nothing approved yet": (
        [row("N1", "Nina", "7710", payable=False)], {"N1": route("payroll@two.test", "Accounting")},
        [], {ds.NOT_PAYABLE}),
    "two payers, neither flagged default": (
        [row("V1", "Vik", "V-1"), row("V2", "Val", "V-2")],
        {"V1": route(None, None, "no default payer"), "V2": route(None, None, "no default payer")},
        [], {ds.UNROUTABLE}),
    "payer is the store's own district manager, who has no email": (
        [row("L1", "Lee", "L-1")], {"L1": route(None, "Their own DM", "no email for that manager")},
        [], {ds.UNROUTABLE}),
}


@pytest.mark.parametrize("shape", sorted(TENANT_SHAPES))
def test_every_tenant_shape_gets_its_own_answer_with_its_own_reasons(shape):
    rows, routing, want_in, want_reasons = TENANT_SHAPES[shape]
    out = ds.build(rows, selection=[], visible=None, routing=routing)
    assert [r["employee_id"] for r in out["included"]] == want_in
    assert {x["reason"] for x in out["excluded"]} == want_reasons
    assert all(x["why"] for x in out["excluded"])
    if not want_in:
        assert out["included_empty"] and "Nobody is being paid" in out["summary"]


def test_one_tenants_ticked_id_cannot_pull_their_row_into_anothers_answer():
    mine = [row("A1", "Ada", "B-1")]
    out = ds.build(mine, selection=["A1", "V1"], visible=None,
                   routing={"A1": route("payroll@one.test"), "V1": route("payroll@other.test")})
    assert [r["employee_id"] for r in out["included"]] == ["A1"]
    assert [(x["employee_id"], x["reason"]) for x in out["excluded"]] == [("V1", ds.NOT_ON_BOARD)]
    assert {g["to"] for g in out["groups"]} == {"payroll@one.test"}


def test_the_rule_holds_no_tenant_vocabulary_of_its_own():
    import inspect
    body = inspect.getsource(ds).lower()
    for word in ("boost", "verizon", "metro", "luxelink", "cellfonz", "vzone", "logistics"):
        assert word not in body
