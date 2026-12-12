"""An achievement award is flat, dated at both ends, and paid on the record that pays (§COMMCALC-122).

OWNER DIRECTIVE 2026-12-11: *"3 is the minimum to qualify for the spiff of $10 only for the month of
December"*.

These tests are the behavioural half of `harness_achievement_bonus.py`. They are DB-free and name the
tenant's declaration explicitly every time — no fixture carries a house metric, level or amount,
because a default that is really one tenant's promotion is the per-tenant code RULE TWO forbids.
"""
from app.modules.commcalc import achievement_bonus as ab


def _dec(**over):
    """The owner's own ruling, spelled out. Every test that needs a different ruling says so."""
    d = {"label": "December trade-in spiff", "metric_key": "tradein", "level": 3, "amount": 10,
         "effective_from": "December 2026", "effective_to": "December 2026"}
    d.update(over)
    return d


# ── THE WINDOW ────────────────────────────────────────────────────────────────────────────────────

def test_the_declared_month_pays():
    awards, ignored = ab.resolve_awards([_dec()], "December 2026", {"tradein"})
    assert ignored == []
    assert [a["amount"] for a in awards] == [10.0]


def test_a_one_month_award_does_not_pay_the_month_after():
    """The whole point of `effective_to`: payout_config declarations carry FORWARD (§COMMCALC-109),
    so without an end this award would be paid in January and every month after, forever."""
    awards, ignored = ab.resolve_awards([_dec()], "January 2027", {"tradein"})
    assert awards == []
    assert [i["reason"] for i in ignored] == ["not in force for this period"]


def test_a_one_month_award_does_not_pay_the_month_before():
    assert ab.resolve_awards([_dec()], "November 2026", {"tradein"})[0] == []


def test_a_later_month_whose_name_sorts_earlier_is_still_later():
    """'December 2027' < 'January 2027' is True as TEXT while being eleven months after it, so a
    string compare keeps a bounded award alive for most of the following year and reads perfectly."""
    jan = _dec(effective_from="January 2027", effective_to="January 2027")
    assert ab.resolve_awards([jan], "December 2027", {"tradein"})[0] == []


def test_the_same_month_spelled_the_other_way_is_the_same_month():
    iso = _dec(effective_from="2026-12", effective_to="2026-12")
    assert len(ab.resolve_awards([iso], "December 2026", {"tradein"})[0]) == 1


def test_an_award_with_no_end_is_in_force_and_says_so():
    awards, _ = ab.resolve_awards([_dec(effective_to="")], "March 2030", {"tradein"})
    assert [a["unbounded"] for a in awards] == [True]


def test_an_award_with_an_end_is_not_reported_as_unbounded():
    awards, _ = ab.resolve_awards([_dec()], "December 2026", {"tradein"})
    assert [a["unbounded"] for a in awards] == [False]


# ── WHICH RECORD COUNTS ───────────────────────────────────────────────────────────────────────────

def test_the_paying_record_wins_over_the_carriers_score():
    """Measured on the house org for December 1-11 2026: the till showed 55 trade-ins and 8 reps at
    three or more, the carrier's advocate report 49 and 7. A bonus is money, so the declared paying
    basis (`trade_in_basis`, owner ruling 2026-10-12: the till) decides it."""
    assert ab.value_for("tradein", {"tradein": 2}, {"trade_ins": 3}) == 3.0


def test_a_metric_with_no_declared_paying_record_is_judged_on_the_kpi_score():
    assert ab.value_for("atu", {"atu": 61}, {"trade_ins": 99}) == 61.0


def test_a_paying_record_the_engine_did_not_compute_falls_back_honestly():
    """The plan engine computes no till counts, so an award there is judged on the only number that
    branch measured — never on a count it never made."""
    assert ab.value_for("tradein", {"tradein": 4}, {}) == 4.0


# ── REACHING IT, AND NOT ──────────────────────────────────────────────────────────────────────────

def test_reaching_the_level_exactly_pays():
    awards, _ = ab.resolve_awards([_dec()], "December 2026", {"tradein"})
    assert ab.compute(awards, {}, {"trade_ins": 3})[0] == 10.0


def test_exceeding_the_level_pays_the_same_flat_sum():
    awards, _ = ab.resolve_awards([_dec()], "December 2026", {"tradein"})
    assert ab.compute(awards, {}, {"trade_ins": 30})[0] == 10.0


def test_falling_short_pays_nothing():
    awards, _ = ab.resolve_awards([_dec()], "December 2026", {"tradein"})
    assert ab.compute(awards, {}, {"trade_ins": 2})[0] == 0.0


def test_a_level_nobody_measured_was_not_reached_and_says_so():
    awards, _ = ab.resolve_awards([_dec()], "December 2026", {"tradein"})
    total, rows = ab.compute(awards, {}, {})
    assert total == 0.0
    assert rows[0]["measured"] is False and rows[0]["value"] is None


def test_a_measured_zero_is_a_different_fact_from_an_unmeasured_one():
    awards, _ = ab.resolve_awards([_dec()], "December 2026", {"tradein"})
    _total, rows = ab.compute(awards, {"tradein": 0}, {})
    assert rows[0]["measured"] is True and rows[0]["value"] == 0.0


def test_an_operator_the_tenant_declared_is_honoured():
    at_most = _dec(op="lte", level=1)
    awards, _ = ab.resolve_awards([at_most], "December 2026", {"tradein"})
    assert ab.compute(awards, {}, {"trade_ins": 1})[0] == 10.0
    assert ab.compute(awards, {}, {"trade_ins": 2})[0] == 0.0


def test_an_unrecognised_operator_reads_as_the_minimum_direction():
    assert ab.resolve_op("sideways") == ab.OP_DEFAULT == "gte"


# ── THE TENANT'S OWN VOCABULARY ───────────────────────────────────────────────────────────────────

def test_an_award_on_a_metric_this_tenant_does_not_measure_is_reported_not_paid():
    awards, ignored = ab.resolve_awards([_dec(metric_key="doorcount")], "December 2026", {"tradein"})
    assert awards == []
    assert "not measured on" in ignored[0]["reason"]


def test_one_tenants_declaration_never_leaks_into_another():
    """A tenant that declared nothing has NO award. There is no house list behind the argument."""
    assert ab.resolve_awards(None, "December 2026", {"tradein"}) == ([], [])
    assert ab.resolve_awards([], "December 2026", {"tradein"}) == ([], [])


def test_the_same_declaration_judged_for_two_tenants_uses_each_ones_own_number():
    awards, _ = ab.resolve_awards([_dec()], "December 2026", {"tradein"})
    tenant_a = ab.compute(awards, {}, {"trade_ins": 5})
    tenant_b = ab.compute(awards, {}, {"trade_ins": 1})
    assert tenant_a[0] == 10.0 and tenant_b[0] == 0.0


def test_a_vocabulary_that_was_not_asked_about_is_not_checked():
    """`metric_keys=None` means the question was not asked — a caller with no definitions to hand
    must not have its award refused on a check that could not be made."""
    awards, ignored = ab.resolve_awards([_dec(metric_key="anything")], "December 2026", None)
    assert len(awards) == 1 and ignored == []


# ── AN UNFINISHED DECLARATION ─────────────────────────────────────────────────────────────────────

def test_a_declaration_missing_its_level_pays_nothing_and_is_reported():
    awards, ignored = ab.resolve_awards([{"metric_key": "tradein", "amount": 10}], "December 2026")
    assert awards == [] and ignored[0]["reason"] == "names no level to reach"


def test_a_declaration_missing_its_amount_pays_nothing_and_is_reported():
    awards, ignored = ab.resolve_awards([{"metric_key": "tradein", "level": 3}], "December 2026")
    assert awards == [] and ignored[0]["reason"] == "names no amount"


def test_rubbish_cannot_crash_a_pay_run():
    awards, ignored = ab.resolve_awards(["nonsense", None, 7], "December 2026")
    assert awards == [] and [i["reason"] for i in ignored] == ["not a declaration"] * 3


def test_the_save_refuses_what_the_engine_merely_tolerates():
    """The engine is forgiving so a stored row can never crash payroll; the SAVE is not, because a
    stored promise that can never pay tells nobody (§69.7 — a rule he cannot see is broken is a rule
    he cannot fix)."""
    assert ab.validate([{"metric_key": "tradein", "level": 3}]) != []
    assert ab.validate([_dec()], {"tradein"}) == []


def test_a_negative_award_is_refused_because_an_award_is_a_payment():
    assert "negative" in ab.validate([_dec(amount=-10)])[0]["problem"]


def test_a_window_that_ends_before_it_starts_is_refused():
    bad = _dec(effective_from="March 2027", effective_to="January 2027")
    assert [p["problem"] for p in ab.validate([bad])] == ["ends before it starts"]


def test_an_unplaceable_month_is_refused_without_also_claiming_it_ends_too_early():
    problems = [p["problem"] for p in ab.validate([_dec(effective_from="Smarch")])]
    assert len(problems) == 1 and "can place" in problems[0]


# ── THE PAY ROW ───────────────────────────────────────────────────────────────────────────────────

def test_a_tenant_that_declared_nothing_gets_no_stamp_so_its_rows_are_unchanged():
    row = {"total_payout": 100.0}
    ab.stamp(row, 0.0, [])
    assert row == {"total_payout": 100.0}


def test_the_stamp_records_the_amount_and_the_reasoning():
    awards, _ = ab.resolve_awards([_dec()], "December 2026", {"tradein"})
    total, rows = ab.compute(awards, {}, {"trade_ins": 4})
    row = ab.stamp({}, total, rows)
    assert row[ab.ROW_AMOUNT] == 10.0
    assert row[ab.ROW_AWARDS]["awards"][0]["value"] == 4.0


def test_the_gate_withholds_the_award_and_the_record_agrees_with_the_money():
    awards, _ = ab.resolve_awards([_dec()], "December 2026", {"tradein"})
    total, rows = ab.compute(awards, {}, {"trade_ins": 4})
    row = ab.stamp({}, total, rows, 0.0)
    assert row[ab.ROW_AMOUNT] == 0.0
    assert row[ab.ROW_AWARDS]["awards"][0]["paid"] == 0.0
    assert row[ab.ROW_AWARDS]["earned"] == 10.0
    assert "gate" in row[ab.ROW_AWARDS]["withheld"].lower()


def test_a_row_no_award_touched_adds_nothing_to_a_plan_payout():
    assert ab.row_amount({}) == 0.0
    assert ab.row_amount({"total_payout": 500}) == 0.0


def test_an_award_can_never_be_a_deduction():
    assert ab.row_amount({ab.ROW_AMOUNT: -50}) == 0.0


def test_the_stamp_is_dropped_when_its_column_has_not_landed_yet():
    rows = [{ab.ROW_AMOUNT: 10, "total_payout": 110}]
    ab.drop_unsupported_fields(rows, {})
    assert rows == [{"total_payout": 110}], "the money stays; only the record waits"


def test_the_stamp_is_kept_when_its_column_is_there():
    rows = [{ab.ROW_AMOUNT: 10, "total_payout": 110}]
    ab.drop_unsupported_fields(rows, {ab.ROW_AMOUNT: True, ab.ROW_AWARDS: True})
    assert rows[0][ab.ROW_AMOUNT] == 10
