"""§COMMCALC-131 — the SWEEP's residual-gap answer, for every tenant, from its own feed.

The unit tests pin the verdicts; these pin the one caller that produces them —
`watchdog_router._residual_gap_inputs`, `._residual_evidence_shape` and `._area_note` — over two
tenants whose residual records are shaped completely differently, so neither tenant's feed can reach
the other's answer and neither gets the other's sentence.

THE MEASURED DEFECT THIS GUARDS (live, 2026-12-16). A per-number residual flag answers for the
tenant whose carrier reports a payout per phone line per month. The master-agent-fed tenant's
trailing-month commission is just as real — $529,043.19 over 24,330 rows — and NONE of it names a
phone line or a device: every activation order appears on that cash report exactly once, in its
activation month. So the per-number question has no answer there, and a flag that returned an empty
list would have told that company its carrier owes it nothing.
"""
import pytest

from app.modules.commcalc import watchdog_router as W
from app.modules.commcalc import residual_gap as RG
from app.modules.commcalc import flag_registry as REG
from tests.fakes.supabase import FakeSupabase

PER_NUMBER_TENANT = "00000000-0000-0000-0000-000000000001"
ORDER_LINKED_TENANT = "854f6d7b-3b6b-4f4a-9f2f-6a6bd1d2f0aa"
PERIOD = "December 2026"


def _mi(num, year, month, mi=0.0, atu=0.0, status="ACTIVE", deact=None, tout=None,
        org=PER_NUMBER_TENANT):
    return {"org_id": org, "phone_number": num, "device_serial": "", "subscriber_id": "S" + num,
            "customer_plan": "Unlimited Plus", "salesforce_id": "SF1", "rep_username": "tarora",
            "period_year": year, "period_month": month,
            "actual_mi_payout": mi, "actual_atu_payout": atu, "subscriber_status": status,
            "mi_deactivation_date": deact, "residual_transfer_out_date": tout}


def _pay(num, year, month, amount, ptype, org=PER_NUMBER_TENANT):
    return {"org_id": org, "mdn": num, "amount": amount, "payment_type": ptype,
            "period_year": year, "period_month": month}


@pytest.fixture
def client():
    db = FakeSupabase()
    # ── The tenant whose carrier reports a payout per phone line per month. ──────────────────────
    rows = []
    # 5550001 — paid in its first month, then nothing, still reported in the latest month.
    rows.append(_mi("5550001", 2026, 3, mi=4.25))
    for m in (4, 5, 6, 12):
        rows.append(_mi("5550001", 2026, m))
    # 5550002 — paid every month. Not a finding.
    for m in (3, 4, 12):
        rows.append(_mi("5550002", 2026, m, mi=3.0))
    # 5550003 — an activation commission and never a residual.
    for m in (4, 5, 12):
        rows.append(_mi("5550003", 2026, m))
    # 5550004 — the same, but the line ended: a business rule explains the absence.
    rows.append(_mi("5550004", 2026, 4))
    rows.append(_mi("5550004", 2026, 12, status="PORTED-OUT", tout="2026-11-02"))
    db.seed("commcalc.raw_mi", rows)
    db.seed("commcalc.raw_payment_detail", [
        _pay("5550003", 2026, 4, 10.5, "New Activation Bounty - Month 1"),
        _pay("5550004", 2026, 4, 12.0, "New Activation Bounty - Month 1"),
        # A payment with no month-of-life in its own label must NOT count as an activation payment.
        _pay("5550005", 2026, 4, 99.0, "Boost Auto Top-Up"),
        # ...and neither must a trailing month's.
        _pay("5550006", 2026, 4, 11.0, "New Activation Bounty - Month 3"),
    ])
    db.seed("commcalc.store_mapping", [
        {"org_id": PER_NUMBER_TENANT, "salesforce_id": "SF1",
         "store_code": "B-1115", "store_address": "1115 Market St"}])

    # ── The tenant whose trailing commission names no phone line. Its records exist and are real;
    #    they simply cannot answer the per-line question (measured, see the docstring).
    db.seed("commcalc.raw_ma_commission", [
        {"org_id": ORDER_LINKED_TENANT, "imei": "350000000000001",
         "activation_order": "351623427", "spiff_m1": -30.0, "spiff_m3": 0.0,
         "period_year": 2026, "period_month": 8, "line_status": None}])
    db.seed("commcalc.raw_ma_daily_tx", [
        {"org_id": ORDER_LINKED_TENANT, "order_number": "351623427",
         "order_type": "Activation Order", "product_name": "Total Wireless 5G Unlimited $55",
         "retail_cost": -30.0, "period_year": 2026, "period_month": 8},
        # The trailing payment: real money, under its OWN order number.
        {"org_id": ORDER_LINKED_TENANT, "order_number": "398877001",
         "order_type": "PostPaid Additional Spiff",
         "product_name": "TBV MONTH 3 New Activation Commission",
         "retail_cost": -30.0, "period_year": 2026, "period_month": 11}])
    return db


def _findings(db, org_id):
    lines, shape, meta = W._residual_gap_inputs(db, org_id, PERIOD)
    params = REG.rule_params(RG.V_NEVER, [])
    found, summary = RG.assess(lines, params=params, shape=shape)
    return {f["mdn"]: f for f in found}, shape, summary, meta


def test_the_per_number_tenant_gets_both_verdicts_from_its_own_feed(client):
    found, shape, summary, meta = _findings(client, PER_NUMBER_TENANT)
    assert shape == RG.PER_NUMBER and summary["answers"] is True
    assert found["5550001"]["flag_type"] == RG.V_STOPPED
    assert found["5550003"]["flag_type"] == RG.V_NEVER
    assert "5550002" not in found, "a line still being paid is not a finding"
    # OWNER DIRECTIVE 2026-12-16 — "If any line is active at any point both residual is due and
    # commission is due as per laid out in the expected commision structure". 5550004 was paid its
    # month-1 activation bounty and then ported out, and until that ruling the port-out date
    # EXPLAINED the missing residual and suppressed the finding. An end date cannot be put on a line
    # that never existed, so it is now evidence the line RAN: the months it ran are owed, and the
    # sweep raises it. The sentence is still produced and still counted — the end date remains the
    # reason the residual stopped — it just no longer cancels the claim.
    assert "5550004" in found, "a line that ended still earned what it ran for (ruling 2026-12-16)"
    assert found["5550004"]["raised_by_ever_live"] is True
    assert "end date" in str(found["5550004"]["line_live_sentence"]).lower()
    assert summary["explained_by_end_date"] == 1
    assert summary["widened_by_ever_live"] >= 1
    assert meta["residual_rows"] == 13 and meta["truncated"] is False


def test_the_finding_carries_the_rep_and_reaches_a_store_through_the_one_home(client):
    """The residual feed carries no store STRING, so the door behind the number is the only route to
    a district manager's board — and `flag_store_resolver` is the one home that walks it (it also
    refuses a number seen at two doors, which is why the raw door rows are handed to it unreduced)."""
    found, _shape, _s, meta = _findings(client, PER_NUMBER_TENANT)
    f = found["5550001"]
    assert f["epay_salesperson"] == "tarora" and f["source"] == RG.SOURCE
    assert f["period"] == PERIOD and f["period_month"] == 12 and f["period_year"] == 2026
    from app.modules.commcalc import flag_store_resolver as FSR
    FSR.invalidate(PER_NUMBER_TENANT)
    FSR.stamp_flags(client, PER_NUMBER_TENANT, [f], mi_rows=meta["door_rows"])
    assert f["store_code"] == "B-1115"


def test_only_a_first_month_payment_counts_as_the_activation_commission(client):
    """`commission_ledger.month_leg_of` is the one home for the month a label states — a top-up and
    a month-3 bounty are not activation payments and must not start the clock."""
    found, _shape, _s, _m = _findings(client, PER_NUMBER_TENANT)
    assert "5550005" not in found and "5550006" not in found


def test_the_order_linked_tenant_is_told_the_question_cannot_be_answered(client):
    found, shape, summary, _m = _findings(client, ORDER_LINKED_TENANT)
    assert shape == RG.ORDER_LINKED
    assert found == {}, "no finding is invented from records that cannot answer"
    assert summary["answers"] is False
    note = W._area_note(client, ORDER_LINKED_TENANT, "commission")
    assert len(note) > 40, "an empty queue and an unanswered question must read differently"
    assert "cannot be answered" in note


def test_the_tenant_whose_feed_answers_gets_no_excuse_on_its_screen(client):
    # The AREA's note is every one of its detectors' sentences (§COMMCALC-134.3 made it a tuple of
    # providers, because a single callable per area would have swallowed the second detector's
    # "this company declared nothing"). What this test is about is the RESIDUAL sentence: a tenant
    # whose residual feed answers must not be shown it.
    note = W._area_note(client, PER_NUMBER_TENANT, "commission")
    assert "cannot be answered" not in note
    assert RG.unanswerable_note(RG.ORDER_LINKED) not in note
    assert RG.unanswerable_note(RG.NO_FEED) not in note
    assert W._area_note(client, PER_NUMBER_TENANT, "cash") == "", "only declared areas carry a note"


def test_neither_tenants_rows_reach_the_others_answer(client):
    per, _s1, _x, m1 = _findings(client, PER_NUMBER_TENANT)
    order, _s2, _y, m2 = _findings(client, ORDER_LINKED_TENANT)
    assert set(per) and not set(order)
    assert m2["residual_rows"] == 0, "the master-agent tenant has no per-number residual rows at all"
    # ...and a tenant with no feed of any kind is a third, equally explicit answer.
    assert W._residual_evidence_shape(client, "11111111-1111-1111-1111-111111111111") == RG.NO_FEED
