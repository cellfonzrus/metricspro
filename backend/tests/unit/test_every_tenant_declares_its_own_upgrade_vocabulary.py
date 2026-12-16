"""Unit: ★ EVERY TENANT, MEASURED AGAINST ITS OWN DECLARATIONS (owner directive 2026-10-30).

    "there is a problem in the code it should be universal add on of a feture — all features should
     be for all tenanats"

Said of a report that answered one tenant correctly and told the other it had sold nothing, because
the vocabulary DEFAULTED to the first tenant's labels. This file is the cross-tenant half of
§COMMCALC-133: the two things that must both be true of the pay-versus-sold report are

  · each tenant's own shape produces ITS answer, and
  · no tenant's declaration can ever be reached from another tenant's read.

Pure logic over fixtures shaped like each company's own feed. No app, no I/O, no database. The
exhaustive proof is `backend/harness_product_pay_vs_event.py`.
"""
import pytest

from app.modules.commcalc import product_pay_vs_event as M

FIELDS = {"name_field": "n", "amount_field": "amt", "period_field": "p"}

# Four companies, four shapes. The names are each company's own and are DATA here, never a
# vocabulary this platform holds (the fixture-data exemption, CLAUDE.md 2026-12-09).
TENANTS = {
    # The one whose master-agent feed carries this money, measured live 2026-12-16.
    "has_a_ladder": {
        "classes": [
            {"class_key": "up_sold", "label": "Upgrades sold", "product_key": "upgrade",
             "component_role": "event", "sort_order": 10},
            {"class_key": "up_comm", "label": "Upgrade commission", "product_key": "upgrade",
             "component_role": "payment", "sort_order": 20},
            {"class_key": "up_ladder", "label": "Financing ladder", "product_key": "upgrade",
             "component_role": "payment", "sort_order": 30},
        ],
        "maps": [
            {"product_name": "ALPHA Device Upgrade", "product_class": "up_sold", "status": "confirmed"},
            {"product_name": "ALPHA Upgrade Commission", "product_class": "up_comm", "status": "confirmed"},
            {"product_name": "ALPHA LADDER SPF Month 1", "product_class": "up_ladder",
             "status": "confirmed", "ladder_month": 1},
            {"product_name": "ALPHA LADDER SPF Month 2", "product_class": "up_ladder",
             "status": "confirmed", "ladder_month": 2},
        ],
        "rows": [{"n": "ALPHA Device Upgrade", "amt": 0.0, "p": "2026-05"},
                 {"n": "ALPHA Upgrade Commission", "amt": -25.0, "p": "2026-05"},
                 {"n": "ALPHA LADDER SPF Month 1", "amt": -31.12, "p": "2026-05"},
                 {"n": "ALPHA LADDER SPF Month 2", "amt": -15.85, "p": "2026-05"}],
        "expect_paid": 72.0 - 0.03,            # 25 + 31.12 + 15.85
        "expect_sold": 1,
        "expect_ladder": [1, 2],
    },
    # A company that pays upgrades flat, with no ladder at all.
    "flat_only": {
        "classes": [
            {"class_key": "sold", "label": "Upgrades", "product_key": "upgrade",
             "component_role": "event", "sort_order": 10},
            {"class_key": "paid", "label": "Upgrade bounty", "product_key": "upgrade",
             "component_role": "payment", "sort_order": 20},
        ],
        "maps": [
            {"product_name": "BETA UPG", "product_class": "sold", "status": "confirmed"},
            {"product_name": "BETA UPG BOUNTY", "product_class": "paid", "status": "confirmed"},
        ],
        "rows": [{"n": "BETA UPG", "amt": 0.0, "p": "2026-05"},
                 {"n": "BETA UPG BOUNTY", "amt": -40.0, "p": "2026-05"}],
        "expect_paid": 40.0, "expect_sold": 1, "expect_ladder": [],
    },
    # A company that has declared NOTHING. It must be TOLD so, not shown a zero.
    "declares_nothing": {"classes": [], "maps": [], "rows": [{"n": "GAMMA UPG", "amt": -99.0,
                                                              "p": "2026-05"}],
                         "expect_paid": 0.0, "expect_sold": 0, "expect_ladder": []},
    # A company that has declared this product's PAYMENTS and no sale line — half an answer, named.
    "half_declared": {
        "classes": [{"class_key": "paid", "label": "Upgrade pay", "product_key": "upgrade",
                     "component_role": "payment", "sort_order": 10}],
        "maps": [{"product_name": "DELTA UP PAY", "product_class": "paid", "status": "confirmed"}],
        "rows": [{"n": "DELTA UP PAY", "amt": -10.0, "p": "2026-05"}],
        "expect_paid": 10.0, "expect_sold": 0, "expect_ladder": [],
    },
}


def _run(t, rows=None):
    v = M.declared_vocabulary(t["classes"], t["maps"], product_key="upgrade")
    return v, M.build(rows if rows is not None else t["rows"], v, **FIELDS)


@pytest.mark.parametrize("name", sorted(TENANTS))
def test_each_tenant_shape_produces_its_own_answer(name):
    t = TENANTS[name]
    v, out = _run(t)
    if not t["classes"]:
        # ★ NOTHING DECLARED MEANS NOTHING IDENTIFIED, AND THE SURFACE SAYS SO. Never a zero: a zero
        # here reads as "the carrier paid nothing for our upgrades", which is the plausible-looking
        # answer this whole class hides behind.
        assert out["periods"] == [] and out["answers"] is False
        assert out["notice"] == M.NOTHING_DECLARED
        return
    assert out["answers"] is True
    assert out["totals"]["events"] == t["expect_sold"]
    assert round(out["totals"]["paid_total"], 2) == round(t["expect_paid"], 2)
    assert out["ladder_months"] == t["expect_ladder"]


def test_half_a_declaration_is_named_as_half_an_answer():
    _v, out = _run(TENANTS["half_declared"])
    assert out["notice"] == M.HALF_DECLARED
    assert out["totals"]["events"] == 0, "and a zero SALE count is not presented as a measurement"


@pytest.mark.parametrize("mine,theirs", [("has_a_ladder", "flat_only"),
                                         ("flat_only", "has_a_ladder"),
                                         ("has_a_ladder", "half_declared")])
def test_one_tenants_declaration_never_leaks_into_anothers_read(mine, theirs):
    """★ THE SECOND HALF OF THE DIRECTIVE. Run MY declaration over THEIR feed: nothing of theirs may
    be identified, because their product names are not words I have declared."""
    v = M.declared_vocabulary(TENANTS[mine]["classes"], TENANTS[mine]["maps"],
                              product_key="upgrade")
    out = M.build(TENANTS[theirs]["rows"], v, **FIELDS)
    assert out["totals"]["paid_total"] == 0.0 and out["totals"]["events"] == 0
    assert out["totals"]["rows_examined"] == 0, "not one of their rows was read as mine"


def test_a_caller_that_has_not_asked_the_org_cannot_answer():
    """A vocabulary a tenant declares is a REQUIRED argument, never a default with house words
    behind it — the one place this house BANS the house-default pattern."""
    with pytest.raises(ValueError):
        M.build(TENANTS["flat_only"]["rows"], None, **FIELDS)
    with pytest.raises(ValueError):
        M.declared_vocabulary(TENANTS["flat_only"]["classes"], TENANTS["flat_only"]["maps"],
                              product_key="")


def test_a_class_declared_for_another_product_is_not_read():
    t = dict(TENANTS["flat_only"])
    v = M.declared_vocabulary(t["classes"], t["maps"], product_key="phone")
    assert v["answers"] is False and v["notice"] == M.NOTHING_DECLARED


def test_matching_is_exact_so_a_financing_tender_is_not_billed_as_a_handset():
    """`ma_product_class.match`'s own rule, inherited: byte equality after strip(), no lowercasing and
    no `contains`. A model name that merely CONTAINS a declared ladder word must not be counted."""
    v, _out = _run(TENANTS["has_a_ladder"])
    out = M.build([{"n": "Some Handset LADDER 2025 TO", "amt": 599.99, "p": "2026-05"},
                   {"n": "alpha upgrade commission", "amt": -25.0, "p": "2026-05"},
                   {"n": " ALPHA Upgrade Commission ", "amt": -25.0, "p": "2026-05"}],
                  v, **FIELDS)
    assert out["totals"]["rows_examined"] == 1, "only the trailing-space one, which strip() fixes"
    assert out["totals"]["paid_total"] == 25.0
