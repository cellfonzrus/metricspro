"""Unit: the shipment reconciliation's verdicts, and the things it refuses to pretend it knows.

Index §COMMCALC-102. Owner 2026-12-07: the carrier's weekly invoice must be reviewable "and also
tied in to teh employee commission bnased on the shipments for next day . 2day etc and also for
payment purposes".

The proof harness (`backend/harness_shipment_recon.py`) is the house's DB-free lock and carries the
negative controls; this file is the pytest half the development standard asks for, and it leans on
the cases that decide money: which side a gap is on, what is NOT reconciled, and what is never
inferred about a person.
"""
import pytest

from app.modules.commcalc import pos_report_feed as prf
from app.modules.commcalc import shipment_recon as sr

CATALOG = [{"key": "postpaid_count", "label": "Next day"},
           {"key": "2nd_day_3rd_day", "label": "2nd / 3rd day"},
           {"key": "ground", "label": "Ground"},
           {"key": "printing", "label": "Printing"}]
INV_MAP = {"Next Day Air": "postpaid_count", "2nd Day Air": "2nd_day_3rd_day",
           "Ground Residential": "ground"}
POS_MAP = {"NDA": "postpaid_count", "2DA": "2nd_day_3rd_day",
           "Ground Residential": "ground", "Labels": "printing"}


def inv(day, service, amount, qty=1):
    return {"charge_date": day, "service": service, "amount": amount, "quantity": qty}


def pos(day, desc, qty, price, rep="R1"):
    return {"trans_date": day, "product_desc": desc, "quantity": qty, "ext_price": price,
            "salesperson": rep}


def run(invoice, till, **kw):
    kw.setdefault("invoice_line_map", INV_MAP)
    kw.setdefault("pos_line_map", POS_MAP)
    kw.setdefault("catalog", CATALOG)
    return sr.reconcile(invoice, till, **kw)


def row(out, day, key):
    return next(r for r in out["rows"] if r["day"] == day and r["metric_key"] == key)


def test_the_two_sides_own_words_become_one_service():
    out = run([inv("2026-12-01", "Next Day Air", 77.29)],
              [pos("2026-12-01", "NDA", 1, 90.0)])
    r = row(out, "2026-12-01", "postpaid_count")
    assert (r["billed_count"], r["sold_count"], r["verdict"]) == (1, 1, sr.VERDICT_MATCH)


def test_a_gap_in_each_direction_is_its_own_verdict():
    """These cost different things: one is a shipment the store may not have collected for, the
    other is money the carrier has not charged for yet. One 'mismatch' verdict would hide which."""
    short = run([inv("2026-12-01", "Next Day Air", 20.0)], [])
    assert short["rows"][0]["verdict"] == sr.VERDICT_BILLED_NOT_SOLD
    over = run([], [pos("2026-12-01", "NDA", 2, 40.0)])
    assert over["rows"][0]["verdict"] == sr.VERDICT_SOLD_NOT_BILLED
    assert over["rows"][0]["gap"] == 2


def test_a_line_with_no_quantity_is_one_unit_never_zero():
    """A statement's per-shipment line carries no quantity column. Zero would silently drop a
    shipment that was certainly made."""
    out = run([{"charge_date": "2026-12-01", "service": "Next Day Air", "amount": 20.0}], [])
    assert out["rows"][0]["billed_count"] == 1


def test_an_undeclared_service_is_named_with_its_money_never_counted_as_zero():
    out = run([inv("2026-12-02", "Worldwide Saver", 98.0)], [])
    assert out["rows"] == []
    (u,) = out["unmatched"]
    assert (u["side"], u["label"], u["amount"], u["basis"]) == (
        sr.SIDE_INVOICE, "Worldwide Saver", 98.0, prf.BASIS_UNMATCHED)
    assert sr.UNDECLARED_NOTE in out["notes"]


def test_a_service_this_carrier_does_not_bill_is_listed_not_shown_as_a_gap():
    """THE REGRESSION, measured live: printing is declared and rung and the carrier bills none of
    it, so its row read '10 sold, 0 billed, gap 10' — ten packages it had failed to charge for."""
    out = run([inv("2026-12-01", "Next Day Air", 20.0)],
              [pos("2026-12-01", "NDA", 1, 25.0), pos("2026-12-01", "Labels", 10, 14.41)])
    assert all(r["metric_key"] != "printing" for r in out["rows"])
    (nb,) = out["not_billed_by_carrier"]
    assert (nb["metric_key"], nb["sold_count"]) == ("printing", 10)
    assert sr.NOT_BILLED_NOTE in out["notes"]
    assert "printing" not in {u["label"] for u in out["unmatched"]}


@pytest.mark.parametrize("invoice,till,note", [
    ([], [pos("2026-12-01", "NDA", 1, 25.0)], "NO_INVOICE_NOTE"),
    ([inv("2026-12-01", "Next Day Air", 20.0)], [], "NO_POS_NOTE"),
])
def test_an_absent_side_is_stated_not_shown_as_a_gap(invoice, till, note):
    out = run(invoice, till)
    assert getattr(sr, note) in out["notes"]


def test_the_grain_is_on_every_answer():
    assert sr.GRAIN_NOTE in run([], [])["notes"]
    assert "package" in sr.GRAIN_NOTE.lower() and "tracking" in sr.GRAIN_NOTE.lower()


def test_a_rep_count_is_the_tills_own_and_never_the_invoices():
    """This feeds a per-unit incentive, so an invented count is somebody's pay."""
    out = run([inv("2026-12-01", "Next Day Air", 20.0), inv("2026-12-01", "Next Day Air", 20.0)],
              [pos("2026-12-01", "NDA", 1, 25.0, rep="R9")])
    (r,) = out["by_rep"]
    assert (r["salesperson"], r["counts"]["postpaid_count"]) == ("R9", 1)
    assert "billed_count" not in r


def test_a_tenant_that_declares_nothing_identifies_nothing_and_is_told_so():
    """Owner 2026-10-30: nothing declared means nothing identified, and the surface says so — never
    a silent fall back to another tenant's words."""
    out = run([inv("2026-12-01", "Next Day Air", 20.0)], [pos("2026-12-01", "NDA", 1, 25.0)],
              catalog=[])
    assert out["rows"] == []
    assert sr.NOTHING_DECLARED_NOTE in out["notes"]
    assert len(out["unmatched"]) == 2


def test_the_catalog_cannot_be_defaulted():
    with pytest.raises(TypeError):
        sr.reconcile([], [], invoice_line_map=INV_MAP, pos_line_map=POS_MAP)


def test_one_tenants_declaration_never_reads_another_tenants_lines():
    """Two tenants, each with its OWN catalog and its OWN feed wording. Neither tenant's
    declaration may identify the other's line — the whole of the 2026-10-30 rule in one test.

    Tenant B's service is "EXPRESS 1" and its catalog calls the metric "Air express", so nothing in
    A's declaration can reach it by label either. The assertion that matters is the LAST one: A's
    own wording, read with B's declaration, identifies nothing.
    """
    b_catalog = [{"key": "air_express", "label": "Air express"}]
    b_map = {"EXPRESS 1": "air_express"}
    a_only = run([inv("2026-12-01", "EXPRESS 1", 30.0)], [])
    assert a_only["rows"] == [] and a_only["unmatched"][0]["label"] == "EXPRESS 1"
    b_only = run([inv("2026-12-01", "EXPRESS 1", 30.0)], [], catalog=b_catalog,
                 invoice_line_map=b_map)
    assert b_only["rows"][0]["metric_key"] == "air_express"
    crossed = run([inv("2026-12-01", "Next Day Air", 30.0)], [], catalog=b_catalog,
                  invoice_line_map=b_map)
    assert crossed["rows"] == [], "tenant B's declaration must not identify tenant A's wording"
    assert crossed["unmatched"][0]["basis"] == prf.BASIS_UNMATCHED


def test_the_money_is_summed_per_day_and_service_to_the_cent():
    out = run([inv("2026-12-01", "Next Day Air", 77.29), inv("2026-12-01", "Next Day Air", 64.10)],
              [])
    r = out["rows"][0]
    assert (r["billed_count"], r["billed_amount"], r["billed_lines"]) == (2, 141.39, 2)
    assert out["summary"]["billed_amount"] == 141.39
