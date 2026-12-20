"""§POS-27 — the X report, the Z report, and the closing reconciled with the till's own sales.

Written failing first. Every assertion is about the PURE module: it is handed the org's offered
tenders, the day's payments and the day's sales, and it never asks a database or an org anything.
"""
import pytest

from app.modules.pos import register_report as rr
from app.modules.pos import tender_vocabulary as tv

OFFERED = tv.offered({})            # cash, credit_card, debit_card, check, terms
PAY = [
    {"payment_method": "cash", "amount": 120.00},
    {"payment_method": "cash", "amount": 30.00},
    {"payment_method": "credit_card", "amount": 250.00},
    {"payment_method": "terms", "amount": 400.00},     # settles later — not in the drawer, not cash
]
SALES = [
    {"id": "s1", "total": 150.00, "subtotal": 140.00, "tax_total": 10.00, "discount_total": 5.00,
     "status": "completed", "receipt_type": "sale"},
    {"id": "s2", "total": 250.00, "subtotal": 230.00, "tax_total": 20.00, "discount_total": 0.0,
     "status": "completed", "receipt_type": "sale"},
    {"id": "s3", "total": 400.00, "subtotal": 400.00, "tax_total": 0.0, "discount_total": 0.0,
     "status": "completed", "receipt_type": "sale"},
]


# ── the org's vocabulary is a required argument, never a default ────────────────────────────────
def test_the_offered_tenders_are_required():
    with pytest.raises(TypeError):
        rr.x_report(opening_float=100.0, payments=PAY, sales=SALES)          # no `offered`
    with pytest.raises(ValueError):
        rr.x_report(None, opening_float=100.0, payments=PAY, sales=SALES)


def test_the_z_report_asks_for_them_too():
    with pytest.raises(ValueError):
        rr.z_report(None, opening_float=100.0, payments=PAY, sales=SALES, counts={})


# ── the sales summary ───────────────────────────────────────────────────────────────────────────
def test_the_sales_summary_counts_what_the_till_rang():
    s = rr.sales_summary(SALES)
    assert s["sales"] == 3
    assert s["gross"] == 800.00
    assert s["tax"] == 30.00
    assert s["discounts"] == 5.00
    assert s["net"] == 770.00                     # gross less tax
    assert s["average_sale"] == 266.67


def test_a_void_is_counted_as_a_void_and_not_as_a_sale():
    rows = SALES + [{"id": "v1", "total": 99.0, "subtotal": 99.0, "tax_total": 0.0,
                     "discount_total": 0.0, "status": "voided", "receipt_type": "sale"}]
    s = rr.sales_summary(rows)
    assert s["sales"] == 3 and s["gross"] == 800.00
    assert s["voids"] == 1 and s["voided_value"] == 99.0


def test_a_refund_reduces_the_day_and_is_named():
    rows = SALES + [{"id": "r1", "total": -60.0, "subtotal": -60.0, "tax_total": 0.0,
                     "discount_total": 0.0, "status": "completed", "receipt_type": "refund"}]
    s = rr.sales_summary(rows)
    assert s["refunds"] == 1 and s["refunded_value"] == -60.0
    assert s["gross"] == 740.00

def test_an_empty_day_is_zero_and_not_an_error():
    s = rr.sales_summary([])
    assert s["sales"] == 0 and s["gross"] == 0.0 and s["average_sale"] == 0.0


# ── the X report: mid-day, read-only, nothing counted ───────────────────────────────────────────
def test_the_x_report_says_what_is_expected_and_counts_nothing():
    x = rr.x_report(OFFERED, opening_float=100.0, payments=PAY, sales=SALES)
    assert x["kind"] == "X"
    assert x["final"] is False
    cash = next(r for r in x["tenders"]["rows"] if r["key"] == "cash")
    assert cash["expected"] == 250.00             # 100 float + 150 taken
    assert cash["counted"] is None and cash["variance"] is None
    assert x["tenders"]["counted_total"] == 0.0


def test_the_x_report_carries_the_day_beside_the_drawer():
    x = rr.x_report(OFFERED, opening_float=100.0, payments=PAY, sales=SALES)
    assert x["sales"]["gross"] == 800.00
    assert x["drawer_expected"] == 250.00


# ── the Z report: the close, counted ────────────────────────────────────────────────────────────
def test_the_z_report_is_final_and_carries_the_count():
    z = rr.z_report(OFFERED, opening_float=100.0, payments=PAY, sales=SALES,
                    counts={"cash": 245.00, "credit_card": 250.00, "debit_card": 0,
                            "check": 0, "terms": 400.00})
    assert z["kind"] == "Z" and z["final"] is True
    cash = next(r for r in z["tenders"]["rows"] if r["key"] == "cash")
    assert cash["counted"] == 245.00 and cash["variance"] == -5.00
    assert cash["over_short"] == "short"
    assert z["over_short"] == "short" and z["variance_total"] == -5.00


def test_an_uncounted_leg_is_not_a_balanced_one():
    z = rr.z_report(OFFERED, opening_float=100.0, payments=PAY, sales=SALES,
                    counts={"cash": 250.00})
    other = next(r for r in z["tenders"]["rows"] if r["key"] == "credit_card")
    assert other["counted"] is None and other["variance"] is None
    assert z["tenders"]["counted_all"] is False


# ── payments on a tender the org does not offer are REPORTED, never dropped ─────────────────────
def test_money_on_a_tender_the_org_does_not_offer_is_reported():
    x = rr.x_report(OFFERED, opening_float=0.0,
                    payments=PAY + [{"payment_method": "card_external", "amount": 75.0}],
                    sales=SALES)
    assert [u["key"] for u in x["tenders"]["unrecognised"]] == ["card_external"]


# ── THE RECON IS NOT HERE, AND THAT IS THE POINT ────────────────────────────────────────────────
def test_this_module_does_not_carry_a_second_closing_recon():
    """`closing/router._closing_summary_for_date` already compares a store-day's DECLARED cash and
    credit against whatever the one resolver returns (`money_recon`), so declaring the `pos` basis
    reconciles the closing against this platform's own sales with no new comparison. A leg-by-leg
    comparison living here too would be the sibling derivation the house forbids — the first draft had
    one and the duplicate check killed it."""
    assert not hasattr(rr, "closing_recon")
    assert not hasattr(rr, "RECON_LEGS")


# ── the recon axis is the HOUSE axis, dereferenced, never respelled here ────────────────────────
def test_the_register_legs_fold_through_the_declared_recon_class():
    legs = rr.register_legs(OFFERED, PAY)
    assert legs["cash"] == 150.00                 # cash only
    assert legs["card"] == 250.00                 # credit_card → the card gate
    assert legs["total"] == 800.00


def test_a_tender_whose_class_the_house_does_not_declare_is_reported_not_guessed():
    # ★ MEASURED 2026-12-19: the register has offered a Check button since §POS-15 and
    #   `closing.tender_class('Check')` places it NOWHERE. An unplaced tender must be named, never
    #   quietly folded into `other` as though somebody had decided.
    legs = rr.register_legs(OFFERED, [{"payment_method": "check", "amount": 90.0}])
    assert legs["unclassed"] == 90.0
    assert "check" in legs["unclassed_keys"]
    assert legs["cash"] == 0.0 and legs["card"] == 0.0 and legs["other"] == 0.0
