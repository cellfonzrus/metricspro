"""UNIT: the shipment authority — which side pays when the bill and the till disagree.

Index §COMMCALC-104. The house's DB-free lock is `backend/harness_shipment_authority.py`, which
carries the owner's own ruling as its oracle and the three zeros as its negative half. These tests
are the PROPERTIES — the things that must hold for every input, not only the fixtures — because an
arithmetic rule that is right on two examples and loses a shipment on the third is somebody's pay.
"""
import itertools

import pytest

from app.modules.commcalc import shipment_authority as sa


@pytest.mark.parametrize("till,billed", list(itertools.product(range(0, 7), range(0, 7))))
def test_the_bill_is_the_count_whenever_it_covers_the_day(till, billed):
    v = sa.payable_count(sa.AUTHORITY_INVOICE, till_count=till, billed_count=billed,
                         invoice_landed=True)
    assert v["count"] == billed
    assert v["adjustment"] == billed - till


@pytest.mark.parametrize("till,billed", list(itertools.product(range(0, 7), range(0, 7))))
def test_no_input_can_reduce_a_count_while_the_bill_is_absent(till, billed):
    """Over every pair, each of the three absences leaves the till's figure alone. This is the
    property the live data demanded: eighteen rung, nothing billed, nothing yet arrived."""
    for kwargs in ({"invoice_landed": False},
                   {"invoice_landed": True, "carrier_bills": False}):
        v = sa.payable_count(sa.AUTHORITY_INVOICE, till_count=till, billed_count=billed, **kwargs)
        assert v["count"] == till and v["adjustment"] == 0
    v = sa.payable_count(sa.AUTHORITY_TILL, till_count=till, billed_count=billed,
                         invoice_landed=True)
    assert v["count"] == till and v["adjustment"] == 0


@pytest.mark.parametrize("payable", range(0, 13))
@pytest.mark.parametrize("rang", [(1,), (4, 3), (1, 1, 1), (5, 0), (2, 2, 2, 1), (0, 0)])
def test_a_split_always_sums_to_the_payable_count_and_never_goes_negative(payable, rang):
    by_rep = {chr(ord("a") + i): n for i, n in enumerate(rang)}
    got = sa.apportion(payable, by_rep)
    assert set(got) == set(by_rep), "no rep is dropped and none is invented"
    assert all(v >= 0 for v in got.values())
    if sum(rang):
        assert sum(got.values()) == payable, "not one shipment is lost or created by rounding"
    else:
        assert sum(got.values()) == 0, "nobody rang anything, so nobody is credited"


@pytest.mark.parametrize("rang", [(4, 3), (7, 1, 1), (2, 2)])
def test_a_rep_who_rang_more_is_never_credited_less(rang):
    by_rep = {chr(ord("a") + i): n for i, n in enumerate(rang)}
    got = sa.apportion(5, by_rep)
    order = sorted(by_rep, key=lambda k: -by_rep[k])
    for bigger, smaller in zip(order, order[1:]):
        if by_rep[bigger] > by_rep[smaller]:
            assert got[bigger] >= got[smaller]


def test_the_split_is_stable_whatever_order_the_reps_arrive_in():
    a = sa.apportion(5, {"Rana": 4, "Imran": 3})
    b = sa.apportion(5, {"Imran": 3, "Rana": 4})
    assert a == b, "pay may not depend on dictionary iteration order"


@pytest.mark.parametrize("bad", ["carrier", "INVOICES", "till ", "0", "none"])
def test_a_value_nobody_declared_is_refused_rather_than_guessed(bad):
    if bad.strip().lower() in sa.AUTHORITIES:
        pytest.skip("that one is a real value, whitespace aside")
    with pytest.raises(ValueError):
        sa.resolve(bad)


def test_every_reason_is_reachable_and_each_names_one_situation():
    seen = set()
    for raw, landed, bills, till, billed in (
            (sa.AUTHORITY_TILL, True, True, 3, 1),
            (sa.AUTHORITY_INVOICE, False, True, 3, 0),
            (sa.AUTHORITY_INVOICE, True, False, 3, 0),
            (sa.AUTHORITY_INVOICE, True, True, 3, 3),
            (sa.AUTHORITY_INVOICE, True, True, 3, 1),
            (sa.AUTHORITY_INVOICE, True, True, 1, 3)):
        seen.add(sa.payable_count(raw, till_count=till, billed_count=billed,
                                  invoice_landed=landed, carrier_bills=bills)["reason"])
    assert seen == set(sa.REASONS), "a reason no input can produce is a reason nobody can act on"
