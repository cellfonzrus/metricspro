"""§COMMCALC-134 — the verdict about a bill payment the settlement report never carried.

OWNER ASK 2026-12-15, answered by the owner on 2026-12-16 ("The store paid the carrier").

These pin the pure mechanism: that a remittance the settlement report has no record of becomes ONE
store-period finding, that a day either report could not answer for is excluded and counted rather
than compared against an absent feed, and that a company whose own declarations cannot answer the
question is TOLD SO IN WORDS instead of being shown a zero.
"""
import pytest

from app.modules.commcalc import billpay_settlement_gap as BSG
from app.modules.commcalc import flag_registry as REG
from app.modules.commcalc import metric_recon as MR

PARAMS = {"min_unsettled_amt": 25.0, "min_store_days": 1}
KW = dict(period="November 2026", period_month=11, period_year=2026)


def recon(pairs, *, processor_present=True, sales_present=True):
    """Rows built by the recon ITSELF, from the legs — never hand-shaped, so a change to the recon's
    row shape shows up here rather than being hidden by a fixture that agrees with nothing."""
    sales = {k: {"amount": v[0]} for k, v in pairs.items() if v[0] is not None}
    proc = {k: {"amount": v[1]} for k, v in pairs.items() if v[1] is not None}
    rows, _ = MR.reconcile_billpay_three_way_days(
        {}, sales, proc, declared_present=False,
        sales_present=sales_present, processor_present=processor_present)
    return rows


def test_a_remittance_the_settlement_report_never_carried_is_one_finding():
    rows = recon({("S1", "2026-11-04"): (500.0, 120.0)})
    findings, summary = BSG.assess(rows, shape=BSG.DECLARED, params=PARAMS, **KW)
    assert len(findings) == 1
    f = findings[0]
    assert f["flag_type"] == BSG.V_NOT_SETTLED
    assert f["source"] == BSG.SOURCE
    assert f["store_address"] == "S1"
    assert f["amount"] == 380.0
    assert "$500.00" in f["description"] and "$120.00" in f["description"]
    assert summary["by_verdict"][BSG.V_NOT_SETTLED] == 1


def test_the_finding_is_store_period_and_names_no_line():
    rows = recon({("S1", "2026-11-04"): (500.0, 120.0)})
    f = BSG.assess(rows, shape=BSG.DECLARED, params=PARAMS, **KW)[0][0]
    assert REG.TYPES[BSG.V_NOT_SETTLED]["grain"] == "store_period"
    assert (f["mdn"], f["imei"], f["subscriber_id"]) == ("", "", "")


def test_a_bill_payment_earns_no_activation_commission_and_the_finding_says_so():
    rows = recon({("S1", "2026-11-04"): (500.0, 120.0)})
    f = BSG.assess(rows, shape=BSG.DECLARED, params=PARAMS, **KW)[0][0]
    assert "no activation commission" in f["description"]


def test_a_day_either_report_could_not_answer_for_is_excluded_and_counted():
    rows = recon({("S1", "2026-11-01"): (400.0, None)}, processor_present=False)
    findings, summary = BSG.assess(rows, shape=BSG.DECLARED, params=PARAMS, **KW)
    assert findings == []
    assert summary["store_days_unanswerable"] == 1
    assert summary["store_days_compared"] == 0


def test_the_period_total_is_what_counts_not_any_one_day():
    rows = recon({("S1", "2026-11-%02d" % d): (100.0, 90.0) for d in range(1, 6)})
    findings, _ = BSG.assess(rows, shape=BSG.DECLARED, params=PARAMS, **KW)
    assert len(findings) == 1 and findings[0]["amount"] == 50.0


def test_the_settlement_report_carrying_more_is_a_different_question():
    rows = recon({("S1", "2026-11-01"): (100.0, 900.0)})
    findings, summary = BSG.assess(rows, shape=BSG.DECLARED, params=PARAMS, **KW)
    assert findings == []
    assert summary["stores_settled_above_remitted"] == 1


def test_a_difference_below_the_threshold_in_force_is_counted_not_accused():
    rows = recon({("S1", "2026-11-01"): (100.0, 90.0)})
    findings, summary = BSG.assess(rows, shape=BSG.DECLARED, params=PARAMS, **KW)
    assert findings == [] and summary["stores_below_threshold"] == 1


@pytest.mark.parametrize("shape", [BSG.NOT_APPLICABLE, BSG.NO_BUCKET, BSG.NO_FEED,
                                   "a_shape_nobody_declared"])
def test_a_company_whose_declarations_cannot_answer_is_told_so_in_words(shape):
    rows = recon({("S1", "2026-11-01"): (9000.0, 0.0)})
    findings, summary = BSG.assess(rows, shape=shape, params=PARAMS, **KW)
    assert findings == []                      # not a zero dressed as a clean result
    assert summary["answers"] is False
    assert len(summary["note"]) > 40           # a sentence a manager reads


def test_a_missing_settlement_report_is_a_data_gap_not_a_settlement_gap():
    assert "data gap" in BSG.unanswerable_note(BSG.NO_FEED)


@pytest.mark.parametrize("kwargs,want", [
    (dict(bucket_declared=True, applicable=True, settlement_feed="feed"), BSG.DECLARED),
    (dict(bucket_declared=True, applicable=False, settlement_feed="feed"), BSG.NOT_APPLICABLE),
    (dict(bucket_declared=False, applicable=True, settlement_feed="feed"), BSG.NO_BUCKET),
    (dict(bucket_declared=True, applicable=True, settlement_feed=None), BSG.NO_FEED),
    # A company that says the reading does not apply is answered FIRST, so it is never told it has
    # no vocabulary for a thing it has told us it does not do.
    (dict(bucket_declared=False, applicable=False, settlement_feed=None), BSG.NOT_APPLICABLE),
])
def test_every_declaration_shape_is_reachable(kwargs, want):
    assert BSG.declaration_shape(**kwargs) == want


def test_a_caller_that_has_not_asked_the_org_cannot_answer():
    with pytest.raises(TypeError):
        BSG.assess(recon({("S1", "2026-11-01"): (500.0, 0.0)}), params=PARAMS, **KW)


def test_the_ruling_is_on_the_type_and_the_label_says_what_the_finding_is():
    assert REG.is_commission_discrepancy(BSG.V_NOT_SETTLED) is True
    assert REG.label_of(BSG.V_NOT_SETTLED).startswith(REG.COMMISSION_DISCREPANCY_PREFIX)


def test_an_absent_declared_leg_is_never_a_fake_zero():
    rows = recon({("S1", "2026-11-01"): (100.0, 60.0)})
    assert rows[0]["declared"] is None
    assert "no_declared_data" in rows[0]["gaps"]
    assert rows[0]["delta_sales_processor"] == 40.0
