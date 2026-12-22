"""A LADDER HAD ONE RATE AND ONE PROMISE FOR ALL OF ITS RUNGS (index §COMMCALC-141).

OWNER, 2026-12-22, on the carrier's new Exclusive Retailer Manual: *"Start building the expected
commissions so we are ready with the commision when they come in"*.

THE TWO DEFECTS, REPRODUCED:

- `test_one_window_rate_prices_a_rung_the_contract_does_not_pay` — the declaration key had no rung,
  so ONE rate answered every rung of a ladder. The carrier's own card pays 50% of the recurring
  charge at rung 1, 75% at rungs 2 and 3 and NOTHING at rungs 4, 5 and 6; the single live
  declaration (75%, rungs 2-6) therefore priced three rungs the agreement does not pay for.
- `test_withdrawable_money_was_counted_as_owed` — nothing could say whether a rung is money the
  carrier OWES or special incentive funding it may withdraw on notice, so a forecast reported both
  as one figure. Measured on the live feed, 1 Nov - 18 Dec 2026, 51.9% of the arriving ladder money
  was withdrawable.

DB-FREE. The rate, the rungs and the promise are the TENANT'S declaration throughout: no rate, no
rung count and no vocabulary of this carrier's is written here or in the code under test.
"""
import pytest

from app.modules.commcalc import carrier_expected_comp as CEC
from app.modules.payables import projected_receipts as PROJ

pytestmark = pytest.mark.unit

TW = "11111111-1111-1111-1111-111111111111"
NAC = "TBV MONTH New Activation Commission"      # the tenant's own statement words
SPFC = "TBV MONTH New Activation SPF"            # ditto — a second component, not a second home
WHEN = "2026-12-22"


def _row(**kw):
    base = {"id": kw.get("rung", "w"), "carrier_id": TW, "product_key": None,
            "component_key": NAC, "plan_category": None, "rung": None, "rate_type": "pct_mrc",
            "value": 0.75, "duration_months": None, "commission_kind": None,
            "spf_notice_days": None, "spf_ends_on": None, "effective_date": "2026-01-01",
            "notes": None}
    base.update(kw)
    return CEC.normalize_row(base)


#: What the carrier's card actually pays, stated once, as DATA.
CARD = [_row(id="r1", rung=1, value=0.50, commission_kind=CEC.KIND_CONTRACTUAL,
             effective_date="2026-11-20"),
        _row(id="r2", rung=2, value=0.75, commission_kind=CEC.KIND_CONTRACTUAL,
             effective_date="2026-11-20"),
        _row(id="r3", rung=3, value=0.75, commission_kind=CEC.KIND_CONTRACTUAL,
             effective_date="2026-11-20"),
        _row(id="r4", rung=4, component_key=SPFC, value=0.75, commission_kind=CEC.KIND_SPF,
             spf_notice_days=5, effective_date="2026-11-20"),
        _row(id="r5", rung=5, component_key=SPFC, value=0.75, commission_kind=CEC.KIND_SPF,
             spf_notice_days=5, effective_date="2026-11-20")]


# ── 1. THE RUNG IS PART OF THE KEY ───────────────────────────────────────────────────────────────
def test_each_rung_resolves_to_its_own_rate():
    for rung, rate in ((1, 0.50), (2, 0.75), (3, 0.75)):
        assert CEC.rate_value(CARD, component=NAC, as_of=WHEN, carrier_id=TW, rung=rung) == rate


def test_one_window_rate_prices_a_rung_the_contract_does_not_pay():
    """THE DEFECT. With no rung in the key, the one declared window row answers every rung alike."""
    window_only = [_row(id="w", value=0.75, commission_kind=CEC.KIND_CONTRACTUAL)]
    for rung in (1, 2, 3, 4, 5, 6):
        assert CEC.rate_value(window_only, component=NAC, as_of=WHEN, carrier_id=TW,
                              rung=rung) == 0.75


def test_a_row_naming_no_rung_still_means_any_rung_in_its_window():
    """Every row declared before this shipped named no rung, and must keep its meaning."""
    window_only = [_row(id="w", value=0.75)]
    assert CEC.rate_value(window_only, component=NAC, as_of=WHEN, carrier_id=TW, rung=4) == 0.75


def test_a_rung_specific_row_beats_a_window_row_on_the_same_date():
    rows = [_row(id="w", value=0.75, effective_date="2026-11-20"),
            _row(id="r4", rung=4, value=0.0, effective_date="2026-11-20")]
    assert CEC.rate_value(rows, component=NAC, as_of=WHEN, carrier_id=TW, rung=4) == 0.0
    assert CEC.rate_value(rows, component=NAC, as_of=WHEN, carrier_id=TW, rung=2) == 0.75


def test_a_rung_below_one_is_refused_rather_than_stored():
    with pytest.raises(Exception):
        CEC._as_rung(0)
    with pytest.raises(Exception):
        CEC._as_rung(-3)


def test_the_rung_is_in_the_key_so_two_rungs_cannot_collide():
    assert "rung" in CEC.KEY_FIELDS


# ── 2. THE PROMISE ───────────────────────────────────────────────────────────────────────────────
def test_an_absent_kind_is_unstated_and_not_a_promise():
    """The STORED row keeps its silence; the RESOLUTION names that silence `unstated`, which is
    deliberately not one of the kinds a row may hold. Reading it as `contractual` would manufacture
    the very promise this fixes."""
    assert _row(id="w")["commission_kind"] is None
    res = CEC.resolve([_row(id="w")], component=NAC, as_of=WHEN, carrier_id=TW)
    assert res.commission_kind == CEC.KIND_UNSTATED
    assert CEC.KIND_UNSTATED not in CEC.COMMISSION_KINDS


def test_only_incentive_funding_is_withdrawable():
    assert CEC.kind_is_withdrawable(CEC.KIND_SPF) is True
    assert CEC.kind_is_withdrawable(CEC.KIND_CONTRACTUAL) is False
    assert CEC.kind_is_withdrawable(CEC.KIND_UNSTATED) is False
    assert CEC.kind_is_withdrawable(None) is False


def test_an_incentive_with_a_past_end_date_has_expired_as_of_a_given_date():
    res = CEC.resolve([_row(id="r", rung=4, commission_kind=CEC.KIND_SPF,
                            spf_ends_on="2026-12-01")],
                      component=NAC, as_of=WHEN, carrier_id=TW, rung=4)
    assert CEC.spf_has_expired(res, as_of="2026-12-22") is True
    assert CEC.spf_has_expired(res, as_of="2026-11-30") is False


def test_expiry_takes_its_date_as_an_argument_and_never_from_the_clock():
    res = CEC.resolve([_row(id="r", rung=4, commission_kind=CEC.KIND_SPF)],
                      component=NAC, as_of=WHEN, carrier_id=TW, rung=4)
    with pytest.raises(TypeError):
        CEC.spf_has_expired(res)


# ── 3. ZERO IS AN ANSWER AND None IS NOT ─────────────────────────────────────────────────────────
def _ladder(rows, first, last, components=(NAC, SPFC)):
    return PROJ.ladder_from_rungs(rows, carrier_id=TW, components=components, first_rung=first,
                                  last_rung=last, as_of=WHEN,
                                  day_convention=PROJ.DAY_ANNIVERSARY,
                                  first_rung_lag_days=3, later_rung_lag_days=3)


def test_a_rung_declared_at_zero_answers_a_figure():
    rows = [_row(id="z", rung=4, value=0.0, commission_kind=CEC.KIND_CONTRACTUAL)]
    total, why = CEC.rung_expectation([_ladder(rows, 4, 4, components=(NAC,))], 4, 40.0, 10)
    assert total == 0.0 and why is None


def test_a_rung_nobody_declared_answers_no_figure_and_a_reason():
    rows = [_row(id="z", rung=4, value=0.0, commission_kind=CEC.KIND_CONTRACTUAL)]
    total, why = CEC.rung_expectation([_ladder(rows, 4, 4, components=(NAC,))], 9, 40.0, 10)
    assert total is None and why


def test_the_two_are_told_apart_by_is_none_and_never_by_truthiness():
    """0.0 is falsy, so a caller testing the total for truthiness reports "the contract pays
    nothing here" and "nobody has declared this" identically — two different claims about money."""
    rows = [_row(id="z", rung=4, value=0.0, commission_kind=CEC.KIND_CONTRACTUAL)]
    lad = [_ladder(rows, 4, 4, components=(NAC,))]
    declared, _ = CEC.rung_expectation(lad, 4, 40.0, 10)
    absent, _ = CEC.rung_expectation(lad, 9, 40.0, 10)
    assert bool(declared) == bool(absent)          # the trap
    assert (declared is None) != (absent is None)  # the test that works


# ── 4. THE FORECAST SPLITS THE PROMISE ───────────────────────────────────────────────────────────
def _acts():
    return [{"date": "2026-12-01", "mrc": 40.0, "count": 10}]


def test_withdrawable_money_was_counted_as_owed():
    """THE SECOND DEFECT. Strip the kinds and every cent reads as owed under the agreement."""
    lad = _ladder(CARD, 1, 5)
    out = PROJ.project(_acts(), ladder=lad, start="2026-12-01", end="2027-06-30", as_of=WHEN)
    assert out["withdrawable_total"] > 0
    assert round(out["contractual_total"] + out["withdrawable_total"]
                 + out["unstated_total"], 2) == round(out["total"], 2)


def test_an_unstated_kind_is_folded_into_neither_side():
    no_kind = [dict(r, commission_kind=None) for r in CARD]
    out = PROJ.project(_acts(), ladder=_ladder(no_kind, 1, 5), start="2026-12-01",
                       end="2027-06-30", as_of=WHEN)
    assert out["contractual_total"] == 0 and out["withdrawable_total"] == 0
    assert out["unstated_total"] > 0


def test_every_row_carries_the_promise_its_money_rests_on():
    out = PROJ.project(_acts(), ladder=_ladder(CARD, 1, 5), start="2026-12-01", end="2027-06-30",
                       as_of=WHEN)
    assert out["rows"]
    assert all("commission_kind" in r for r in out["rows"])


def test_a_rung_no_component_prices_is_absent_rather_than_zero():
    lad = _ladder([r for r in CARD if r["rung"] != 3], 1, 5)
    assert PROJ.rung_rate(lad, 3) is None
    assert PROJ.rung_rate(lad, 2) is not None


# ── 5. NO SECOND HOME, NO SECOND WALK ────────────────────────────────────────────────────────────
def test_the_two_value_reader_is_a_dereference_of_the_detail():
    lad = [_ladder(CARD, 1, 5)]
    detail = CEC.rung_expectation_detail(lad, 2, 40.0, 10)
    assert CEC.rung_expectation(lad, 2, 40.0, 10) == (detail["total"], detail["why"])


def test_the_detail_names_the_promises_its_figure_rests_on():
    detail = CEC.rung_expectation_detail([_ladder(CARD, 1, 5)], 4, 40.0, 10)
    assert detail["kinds"] == (CEC.KIND_SPF,)
    assert round(detail["contractual"] + detail["withdrawable"] + detail["unstated"], 2) \
        == round(detail["total"], 2)


def test_the_human_wording_of_a_promise_has_one_home():
    for kind in CEC.COMMISSION_KINDS + (CEC.KIND_UNSTATED,):
        assert CEC.KIND_LABELS[kind]


# ── 6. TWO DECLARATIONS OF ONE COMPONENT ARE ONE PAYMENT ─────────────────────────────────────────
def _ladder_row(comp, n, val, kind=None, eff="2026-11-20", last=None):
    """A row in the shape `fetch_ladder_rows` returns — the BACKWARD (cohort) path's input."""
    return {"component_key": comp, "product_key": None, "plan_category": None,
            "rate_type": "pct_mrc", "value": val, "first_month": n,
            "duration_months": last if last is not None else n,
            "payout_day_convention": "anniversary", "payout_fixed_day": None, "mrc_gross_up": 0.915,
            "first_rung_lag_days": 3, "later_rung_lag_days": 3, "effective_date": eff, "notes": "",
            "rung": None if last is not None else n, "commission_kind": kind,
            "spf_notice_days": 5 if kind == CEC.KIND_SPF else None, "spf_ends_on": None}


def test_a_rung_rate_beside_a_window_rate_is_not_counted_twice():
    """THE DEFECT, found by running the proposed rate card through the cohort path before writing
    it into SQL: summing every covering ladder answered 150% of the plan."""
    window = _ladder_row(NAC, 2, 0.75, CEC.KIND_CONTRACTUAL, eff="2026-01-01", last=6)
    rung2 = _ladder_row(NAC, 2, 0.75, CEC.KIND_CONTRACTUAL)
    lads, incomplete = CEC.ladders_from_rows([window, rung2])
    assert incomplete == 0
    assert CEC.rung_expectation_detail(lads, 2, 5000.0, 100)["total"] == 3750.0


def test_two_components_paying_one_rung_do_both_count():
    lads, _ = CEC.ladders_from_rows([_ladder_row(NAC, 4, 0.50, CEC.KIND_CONTRACTUAL),
                                     _ladder_row(SPFC, 4, 0.75, CEC.KIND_SPF)])
    assert CEC.rung_expectation_detail(lads, 4, 5000.0, 100)["total"] == 6250.0


def test_the_promise_travels_as_far_as_the_backward_surface():
    """`rung_rate` always read the kind off the ladder; the shaper did not put it there, so every
    cohort cell read as unstated even where the row said otherwise."""
    lads, _ = CEC.ladders_from_rows([_ladder_row(SPFC, 4, 0.75, CEC.KIND_SPF)])
    detail = CEC.rung_expectation_detail(lads, 4, 5000.0, 100)
    assert detail["withdrawable"] == 3750.0 and detail["unstated"] == 0.0


def test_a_rate_that_states_no_promise_still_reads_as_unstated():
    lads, _ = CEC.ladders_from_rows([_ladder_row(NAC, 2, 0.75, None)])
    detail = CEC.rung_expectation_detail(lads, 2, 5000.0, 100)
    assert detail["unstated"] == 3750.0 and detail["contractual"] == 0.0
