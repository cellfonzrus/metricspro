"""§COMMCALC-134 — the SWEEP's remittance answer, for EVERY company, from its own declarations.

The unit tests pin the verdict; these pin the one caller that produces it —
`watchdog_router._billpay_settlement_inputs` and the area note beside it — over the four live
company shapes, so no company's declaration can reach another company's answer and no company gets
another company's sentence.

THE DEFECT CLASS THIS GUARDS (owner directive 2026-10-30, measured again on 2026-12-16). Three of
the four live companies cannot be answered by this check: one declares bill payments NOT APPLICABLE,
one has declared no bill-payment vocabulary at all, and a company with no settlement report loaded
has a DATA gap rather than a settlement gap. A detector that returned an empty list for any of them
would have told that company its carrier owes it nothing — the plausible-looking zero this directive
exists for. Each gets its OWN sentence instead, and the house's words are never behind any of them.

It also pins the half of the design fix that is easiest to un-wire: the commission area's note must
publish BOTH detectors' sentences, not the first one that answers.
"""
import pytest

from app.modules.commcalc import billpay_settlement_gap as BSG
from app.modules.commcalc import watchdog_router as W

PERIOD = "November 2026"
DAYS_IN_PERIOD = 30

DECLARED_BOTH = "00000000-0000-0000-0000-000000000001"
DECLARED_NO_FEED = "11111111-1111-1111-1111-111111111111"
NOT_APPLICABLE = "22222222-2222-2222-2222-222222222222"
DECLARES_NOTHING = "33333333-3333-3333-3333-333333333333"

#: What each company has DECLARED, in the shape `_exec_metric_config(with_sources=True)` returns.
#: `source` is the load-bearing field: 'carrier_preset' and 'default' are somebody ELSE's words, so
#: they are not a declaration and the check must refuse to run on them.
BUCKETS = {
    DECLARED_BOTH:    {"source": "tenant", "applicable": True, "rules": {}, "basis": "count"},
    DECLARED_NO_FEED: {"source": "tenant", "applicable": True, "rules": {}, "basis": "count"},
    NOT_APPLICABLE:   {"source": "tenant", "applicable": False, "rules": {}, "basis": "count"},
    # Nothing of its own: what it "has" is the built-in default, which is another company's words.
    DECLARES_NOTHING: {"source": "default", "applicable": True, "rules": {}, "basis": "count"},
}

#: Which companies have a settlement report that resolves, and the POS lines the counter recorded.
SETTLEMENT = {DECLARED_BOTH: "processor:epay"}
POS_BILLPAY = {("S1", "2026-11-04"): {"amount": 900.0}}
SETTLED = {("S1", "2026-11-04"): {"amount": 100.0}}


@pytest.fixture(autouse=True)
def declarations(monkeypatch):
    """Patch the two SHARED readers and the config read — never a private path. The point of the
    test is that the sweep goes through them, so they are the seam."""
    from app.modules.commcalc import router as CR
    from app.modules.closing import router as CLR

    monkeypatch.setattr(CR, "_exec_metric_config",
                        lambda client, org_id, with_sources=False: {"bill_payment": BUCKETS[org_id]},
                        raising=True)
    monkeypatch.setattr(
        CLR, "_sales_billpay_for_days",
        lambda client, org_id, days: (dict(POS_BILLPAY), "sales_tx", (lambda s: s)), raising=True)
    monkeypatch.setattr(
        CLR, "_pos_billpay_for_days",
        lambda client, org_id, days: (
            (dict(SETTLED), SETTLEMENT[org_id], (lambda s: s)) if org_id in SETTLEMENT
            else ({}, "none", (lambda s: s))), raising=True)


def test_the_company_that_declared_both_is_answered():
    rows, shape, meta = W._billpay_settlement_inputs(None, DECLARED_BOTH, PERIOD)
    assert shape == BSG.DECLARED
    assert meta["days"] == DAYS_IN_PERIOD
    assert meta["settlement_feed"]                      # resolved from the registry, not a literal
    findings, summary = BSG.assess(rows, shape=shape, params={"min_unsettled_amt": 25.0},
                                   period=PERIOD, period_month=11, period_year=2026)
    assert len(findings) == 1 and findings[0]["amount"] == 800.0
    assert summary["note"] == ""


def test_a_company_with_no_settlement_report_gets_a_data_gap_not_a_finding():
    rows, shape, meta = W._billpay_settlement_inputs(None, DECLARED_NO_FEED, PERIOD)
    assert shape == BSG.NO_FEED
    assert rows == []
    assert meta["settlement_feed"] is None
    assert "data gap" in BSG.unanswerable_note(shape)


def test_a_company_that_declared_bill_payments_not_applicable_is_not_swept():
    rows, shape, _meta = W._billpay_settlement_inputs(None, NOT_APPLICABLE, PERIOD)
    assert shape == BSG.NOT_APPLICABLE and rows == []
    assert "declared" in BSG.unanswerable_note(shape)


def test_a_company_that_declared_nothing_is_told_so_and_never_given_house_words():
    rows, shape, _meta = W._billpay_settlement_inputs(None, DECLARES_NOTHING, PERIOD)
    assert shape == BSG.NO_BUCKET and rows == []
    note = BSG.unanswerable_note(shape)
    assert "has not been asked yet" in note


def test_no_companys_declaration_reaches_another_companys_answer():
    shapes = {org: W._billpay_settlement_inputs(None, org, PERIOD)[1]
              for org in (DECLARED_BOTH, DECLARED_NO_FEED, NOT_APPLICABLE, DECLARES_NOTHING)}
    assert len(set(shapes.values())) == 4
    # And re-reading the first company after the others does not inherit their answer.
    assert W._billpay_settlement_inputs(None, DECLARED_BOTH, PERIOD)[1] == BSG.DECLARED


def test_a_period_whose_month_cannot_be_read_is_stated_never_guessed():
    rows, shape, meta = W._billpay_settlement_inputs(None, DECLARED_BOTH, "not a period")
    assert rows == [] and shape == BSG.NO_BUCKET
    assert "states no month" in meta["detail"]


def test_the_commission_area_publishes_every_detectors_sentence(monkeypatch):
    """The design fix's weak point: one callable per area would swallow the second detector."""
    monkeypatch.setitem(W._AREA_NOTES, "commission",
                        (lambda c, o: "first sentence.", lambda c, o: "second sentence."))
    note = W._area_note(None, DECLARED_BOTH, "commission")
    assert "first sentence." in note and "second sentence." in note


def test_one_failing_provider_never_hides_the_others(monkeypatch):
    def boom(_c, _o):
        raise RuntimeError("the feed probe fell over")
    monkeypatch.setitem(W._AREA_NOTES, "commission", (boom, lambda c, o: "still published."))
    assert W._area_note(None, DECLARED_BOTH, "commission") == "still published."


def test_every_declaring_detector_is_wired_into_the_area_notes():
    assert len(W._AREA_NOTES["commission"]) == 2
