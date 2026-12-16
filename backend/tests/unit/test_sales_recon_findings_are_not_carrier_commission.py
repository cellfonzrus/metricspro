"""OWNER DIRECTIVE 2026-12-16: *"take out sales leak from commission discrepancy and make it its own
and redefine sales leak by what it really does than a name sales leak which does not mean anything to
the user"*.

THE CLASS, not the instance. `sales_leak` was ruled INTO the commission-discrepancy family on
2026-12-15 on the strength of the registry's own label ("sale the commission feed never carried").
The detector that writes it — `sales_recon.sync_recon_flags` — compares the tenant's daily sales feed
against its own month-end sales file at transaction grain and opens NO carrier commission feed at any
point. So no finding it writes can be evidence that a carrier owes us money, and the test below is
about the WRITER, not about one type: a fourth type from the same detector inherits the ruling.

A DESCRIPTION IS NOT A MEASUREMENT. That is the whole lesson, and it is what this file pins.
"""
from app.modules.commcalc import flag_registry as reg

#: The detector whose findings compare two of our OWN feeds. Named once.
WRITER = "commcalc/sales_recon.py"


def _written_by_sales_recon():
    return {k: m for k, m in reg.TYPES.items() if m.get("writer") == WRITER}


def test_the_detector_still_writes_the_types_this_file_is_about():
    # A guard that silently guards nothing is the failure mode `harness_subject_set_lock` §B1 exists
    # for, so the membership is asserted EXACTLY rather than as a lower bound.
    assert set(_written_by_sales_recon()) == {
        "sales_leak", "sales_amount_mismatch", "sales_basis_not_loaded"}


def test_no_finding_from_this_detector_is_a_commission_discrepancy():
    for key, meta in _written_by_sales_recon().items():
        assert meta.get("commission_discrepancy") is False, key
        assert reg.is_commission_discrepancy(key) is False, key
        assert key in reg.COMMISSION_DISCREPANCY_RULED_OUT, key
        assert key not in reg.COMMISSION_DISCREPANCY, key


def test_they_are_reviewed_on_their_own_page_and_not_under_carrier_commission():
    for key, meta in _written_by_sales_recon().items():
        assert meta["area"] == "sales_record", key
        assert reg.area_of(key) == "sales_record", key
    assert "sales_record" in reg.AREA_KEYS
    # The heading a manager reads must say what the page is about without naming a table or a vendor.
    blurb = reg.AREA_BLURBS["sales_record"]
    assert "month-end" in blurb and "daily feed" in blurb
    for forbidden in ("raw_sales", "commcalc", "commission"):
        assert forbidden not in blurb.lower(), forbidden


def test_the_label_says_what_the_finding_is_without_the_borrowed_prefix():
    for key in ("sales_leak", "sales_amount_mismatch"):
        label = reg.label_of(key)
        assert not label.startswith(reg.COMMISSION_DISCREPANCY_PREFIX), key
        # "sales leak" means nothing to the person reading it, which is the owner's own point.
        assert "leak" not in label.lower(), key
        assert "month-end" in label.lower(), key


def test_the_carrier_commission_page_now_describes_only_carrier_money():
    assert reg.AREA_LABELS["commission"] == "Carrier Commission"
    for key in reg.types_in_area("commission"):
        assert "commission_discrepancy" in reg.TYPES[key], key
