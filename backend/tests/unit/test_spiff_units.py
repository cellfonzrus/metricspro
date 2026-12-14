"""A per-unit spiff says WHICH RECORD counts its units, and falls back only when one cannot answer.

OWNER ASK 2026-12-14 (index §COMMCALC-123): two new things join the commission mix at a flat rate a
unit, their per-person counts join the daily closing sheet, and — the sentence that decides this
module — *"if tehre is no dataa vaialel in repporting then use teh one entered by the sales rep to
calculate commision"*.

These are the behavioural half of `harness_spiff_units.py`. DB-free. Every test names the tenant's
own declaration explicitly: no fixture carries a product, plan or category the house invented,
because a default that is really one tenant's vocabulary is the per-tenant code RULE TWO forbids.
"""
import pytest

from app.modules.commcalc import spiff_units as su


def _sale(**over):
    r = {"trans_id": "1", "category": "", "department": "", "product_desc": "", "ext_price": 0.0}
    r.update(over)
    return r


# ── §A  the source vocabulary ─────────────────────────────────────────────────────────────────────

def test_a_source_is_parsed_into_kind_and_ref():
    assert su.parse_source("product:internet kit") == {"kind": "product", "ref": "internet kit"}
    assert su.parse_source("metric:starlink_tier_1") == {"kind": "metric", "ref": "starlink_tier_1"}
    assert su.parse_source("name:XFINITY") == {"kind": "name", "ref": "xfinity"}


def test_a_prefix_this_module_does_not_serve_is_refused_not_guessed():
    """The `parse_counterpart` doctrine: an unknown prefix would otherwise count against nothing and
    read as `the rep sold none`, which is a plausible-looking answer and therefore the worst one."""
    assert su.parse_source("recon_class:activation") is None
    assert su.parse_source("product:") is None
    assert su.parse_source("internet kit") is None
    assert su.parse_source("") is None


def test_an_undeclared_spiff_counts_exactly_as_it_does_today():
    """BYTE-IDENTICAL. A spiff with no declared source is the legacy name match, so no live
    declaration moves when this ships."""
    assert su.sources_of({"name": "XFINITY", "rate": 5}) == [{"kind": "name", "ref": "xfinity"}]


# ── §B  the legacy name match, preserved ──────────────────────────────────────────────────────────

def test_the_name_match_counts_a_line_on_category_or_department():
    rows = [_sale(trans_id="1", category="XFINITY"),
            _sale(trans_id="2", department="XFINITY"),
            _sale(trans_id="3", category="Xfinity Refill")]
    got = su.units_for({"name": "XFINITY", "rate": 5}, sale_rows=rows, declared_units={},
                       catalog_keys=set())
    assert got["units"] == 2.0
    assert got["record"] == su.RECORD_FEED


def test_the_name_match_does_not_reach_inside_a_longer_category():
    """`Xfinity Refill` is a bill payment, not a sale. Equality, never containment — 4,338 live
    refill lines against 524 real sales is what containment would have paid."""
    rows = [_sale(category="Xfinity Refill"), _sale(category="RTR Product")]
    got = su.units_for({"name": "XFINITY", "rate": 5}, sale_rows=rows, declared_units={},
                       catalog_keys=set())
    assert got["units"] == 0.0


# ── §C  a product is counted once per SALE ────────────────────────────────────────────────────────

def test_a_product_source_counts_distinct_transactions_not_lines():
    """One sale is one payment. 524 live kit lines carry only 492 transactions, so counting lines
    over-pays by 6% — the same defect the acima spiff was fixed for."""
    rows = [_sale(trans_id="7", product_desc="XFINITY PREPAID XB3V4-INTERNET KIT WO CABLE"),
            _sale(trans_id="7", product_desc="XFINITY PREPAID XB3V4-INTERNET KIT WO CABLE"),
            _sale(trans_id="8", product_desc="xfinity prepaid xb3v3-internet kit wo cable")]
    got = su.units_for({"name": "Xfinity", "rate": 5, "unit_sources": ["product:internet kit"]},
                       sale_rows=rows, declared_units={}, catalog_keys=set())
    assert got["units"] == 2.0
    assert got["source"] == "product:internet kit"


def test_a_product_source_reaches_every_category_the_product_is_filed_under():
    """81 of the 524 live kit lines are filed under category `CellPhone` with a blank department.
    A category match would have missed 15% of the sales it is meant to pay."""
    rows = [_sale(trans_id="1", category="OTHER PRODUCTS", product_desc="XFINITY INTERNET KIT"),
            _sale(trans_id="2", category="CellPhone", department="", product_desc="XFINITY INTERNET KIT")]
    got = su.units_for({"name": "Xfinity", "rate": 5, "unit_sources": ["product:internet kit"]},
                       sale_rows=rows, declared_units={}, catalog_keys=set())
    assert got["units"] == 2.0


def test_a_product_source_never_pays_the_bill_payment_of_the_same_brand():
    rows = [_sale(trans_id="1", category="Bill Payments", product_desc="Xfinity Prepaid Refill")]
    got = su.units_for({"name": "Xfinity", "rate": 5, "unit_sources": ["product:internet kit"]},
                       sale_rows=rows, declared_units={}, catalog_keys=set())
    assert got["units"] == 0.0
    assert got["record"] == su.RECORD_FEED


# ── §D  the rep's own declaration ─────────────────────────────────────────────────────────────────

def test_a_metric_source_pays_what_the_rep_declared_at_closing():
    got = su.units_for({"name": "Starlink Tier 1", "rate": 10,
                        "unit_sources": ["metric:starlink_tier_1"]},
                       sale_rows=[], declared_units={"starlink_tier_1": 3},
                       catalog_keys={"starlink_tier_1"})
    assert got["units"] == 3.0
    assert got["record"] == su.RECORD_DECLARATION


def test_a_metric_the_tenant_has_not_declared_pays_nothing_and_says_why():
    """A rule may not point at something the engine could never measure."""
    got = su.units_for({"name": "Starlink Tier 1", "rate": 10,
                        "unit_sources": ["metric:starlink_tier_1"]},
                       sale_rows=[], declared_units={}, catalog_keys=set())
    assert got["units"] == 0.0
    assert got["answered"] is False
    assert got["record"] == su.RECORD_NONE
    assert "catalog" in got["why"].lower()


def test_a_rep_who_declared_zero_is_answered_with_zero():
    got = su.units_for({"name": "Starlink Tier 1", "rate": 10,
                        "unit_sources": ["metric:starlink_tier_1"]},
                       sale_rows=[], declared_units={"starlink_tier_1": 0},
                       catalog_keys={"starlink_tier_1"})
    assert got["units"] == 0.0
    assert got["answered"] is True
    assert got["record"] == su.RECORD_DECLARATION


# ── §E  THE FALLBACK — the owner's own sentence ───────────────────────────────────────────────────

def test_the_feed_answers_when_it_has_the_rep_and_the_declaration_is_not_read():
    """ONE AUTHORITY, NEVER A SUM (§ACCOUNT-03 at the spiff grain). The feed said 2 and the rep
    typed 5; the answer is 2, not 7 and not 5."""
    rows = [_sale(trans_id="1", product_desc="XFINITY INTERNET KIT"),
            _sale(trans_id="2", product_desc="XFINITY INTERNET KIT")]
    got = su.units_for({"name": "Xfinity", "rate": 5,
                        "unit_sources": ["product:internet kit", "metric:xfinity_sales"]},
                       sale_rows=rows, declared_units={"xfinity_sales": 5},
                       catalog_keys={"xfinity_sales"})
    assert got["units"] == 2.0
    assert got["record"] == su.RECORD_FEED


def test_a_true_zero_in_the_feed_does_not_fall_through_to_the_declaration():
    """A rep who sold all month and sold no Xfinity has been ANSWERED, with zero. Falling through
    there would pay the rep's own typed number over a record that disagreed with it — "a missed gate
    is not a zero" run backwards."""
    rows = [_sale(trans_id="1", product_desc="SOME OTHER PHONE")]
    got = su.units_for({"name": "Xfinity", "rate": 5,
                        "unit_sources": ["product:internet kit", "metric:xfinity_sales"]},
                       sale_rows=rows, declared_units={"xfinity_sales": 5},
                       catalog_keys={"xfinity_sales"})
    assert got["units"] == 0.0
    assert got["record"] == su.RECORD_FEED
    assert got["answered"] is True


def test_the_declaration_pays_when_reporting_has_no_record_of_the_rep():
    """THE OWNER'S SENTENCE: *if there is no data available in reporting then use the one entered by
    the sales rep*. The rep is absent from the feed, so the feed has no opinion to hold."""
    got = su.units_for({"name": "Starlink Tier 2", "rate": 15,
                        "unit_sources": ["product:starlink", "metric:starlink_tier_2"]},
                       sale_rows=[], declared_units={"starlink_tier_2": 4},
                       catalog_keys={"starlink_tier_2"})
    assert got["units"] == 4.0
    assert got["record"] == su.RECORD_DECLARATION
    assert got["source"] == "metric:starlink_tier_2"


def test_every_source_considered_is_reported_with_its_reason():
    got = su.units_for({"name": "Starlink Tier 2", "rate": 15,
                        "unit_sources": ["product:starlink", "metric:starlink_tier_2"]},
                       sale_rows=[], declared_units={"starlink_tier_2": 4},
                       catalog_keys={"starlink_tier_2"})
    assert [c["source"] for c in got["considered"]] == ["product:starlink", "metric:starlink_tier_2"]
    assert got["considered"][0]["answered"] is False
    assert got["considered"][0]["why"]


def test_nothing_answers_pays_nothing_and_is_reported_not_measured():
    got = su.units_for({"name": "Starlink Tier 3", "rate": 20,
                        "unit_sources": ["product:starlink", "metric:starlink_tier_3"]},
                       sale_rows=[], declared_units={}, catalog_keys=set())
    assert got["units"] == 0.0
    assert got["answered"] is False
    assert got["record"] == su.RECORD_NONE
    assert su.pay(got, 20) == 0.0


# ── §F  the money ─────────────────────────────────────────────────────────────────────────────────

def test_pay_is_rate_times_units_and_nothing_else():
    got = su.units_for({"name": "Starlink Tier 3", "rate": 20,
                        "unit_sources": ["metric:starlink_tier_3"]},
                       sale_rows=[], declared_units={"starlink_tier_3": 2},
                       catalog_keys={"starlink_tier_3"})
    assert su.pay(got, 20) == 40.0


def test_a_spiff_with_no_rate_or_no_name_pays_nothing():
    """An unfinished declaration withholds nothing and pays nothing — it is REPORTED, never guessed."""
    assert su.units_for({"name": "", "rate": 5}, sale_rows=[], declared_units={},
                        catalog_keys=set())["answered"] is False
    assert su.is_payable({"name": "Xfinity", "rate": 0}) is False
    assert su.is_payable({"name": "Xfinity", "rate": 5}) is True


# ── §G  multi-tenant (owner directive 2026-10-30) ─────────────────────────────────────────────────

def test_one_tenants_vocabulary_is_never_a_default_behind_another():
    """`catalog_keys` and `sale_rows` are REQUIRED. A caller that has not asked the org cannot
    answer: nothing declared means nothing identified, and the surface says so."""
    with pytest.raises(TypeError):
        su.units_for({"name": "Xfinity", "rate": 5, "unit_sources": ["metric:xfinity_sales"]})


def test_the_module_spells_no_product_plan_or_category_of_its_own():
    """RULE TWO, asserted rather than commented — the module may not name a tenant's words even in
    its own prose, so the owner's ask is cited by index section instead of quoted."""
    import inspect
    src = inspect.getsource(su).lower()
    for word in ("starlink", "xfinity", "boost", "internet kit", "cellphone", "refill"):
        assert word not in src, word
