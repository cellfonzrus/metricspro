"""UNIT: a payable-source map belongs to the tenant only while the tenant still declares that
carrier — and an aging cell carries its own "within the window" count.

OWNER REPORT 2026-11-29, verbatim: *"i ran performance overview and it showed me total in boost
tenat ... Boost / VIP 60 days 1704 841 $196,251.05 / Total / MA 12 days 0 0 $0.00 ... this needs to
be fixed here and everywhere"*.

TWO DEFECTS, both reproduced here before anything was changed.

  · A FOREIGN CARRIER. `commcalc.payable_source_map` was read as the answer to "which carriers does
    this tenant have". It is not: it is the tenant's PAYMENT-SOURCE configuration, and a row left
    behind by a carrier the tenant no longer declares kept answering. Measured live on the house
    org: `commcalc.carrier` holds exactly ONE row, and `payable_source_map` holds TWO — the second
    naming a carrier id that exists in no carrier row at all. The tenant's own declaration
    (`commcalc.carrier`, folded by the one home that already owns that fold) must be dereferenced.

  · A MISSING COLUMN. "Within the window" was derived at each surface that showed it — the screen,
    the spreadsheet and the prose — and the deck did not show it at all, so a row rendered one cell
    short of its own headings and every number slid one column left. The count belongs to the cell
    the fold produces, once.

NOTHING DECLARED MEANS NOTHING IDENTIFIED (project rule 2026-10-30): a tenant that declares no
carrier identifies no map, and the devices are counted on the named "carrier not declared" row
rather than handed to whichever map happens to be first.
"""
from app.modules.payables import unsold_inventory as U
from app.modules.commcalc import device_aging_policy as A

HOUSE = "00000000-0000-0000-0000-000000000001"

#: The two house maps as production holds them (read 2026-11-29). Neither carrier_id is in the
#: org's carrier rows: the ids are orphans of carriers that were replaced.
HOUSE_MAPS = [
    {"carrier_id": "b6e6a2e2-4f5e-4fed-bd88-5203e59733ad", "label": "Boost / VIP",
     "unsold_source": None, "sell_within_days": 60, "warn_after_days": 45},
    {"carrier_id": "b6b2d596-2cd5-48ec-927a-640a2c35281c", "label": "Total / MA",
     "unsold_source": "payable_ledger", "sell_within_days": 12, "warn_after_days": 8},
]
#: The house org's only carrier row, as production holds it.
HOUSE_CARRIERS = [{"id": "5000c36f-37ec-4566-8ca8-f015cd28c2fd", "name": "Boost Mobile",
                   "code": "boost", "is_default": False}]

#: The other tenant's map DOES name its live carrier row, so it is kept by id and never by a word.
OTHER_MAPS = [{"carrier_id": "e5c6d456-e17e-476e-9b67-9d739beac9bd", "label": "Total / MA",
               "unsold_source": "payable_ledger", "sell_within_days": 12, "warn_after_days": 8}]
OTHER_CARRIERS = [{"id": "e5c6d456-e17e-476e-9b67-9d739beac9bd", "name": "Total Wireless",
                   "code": None, "is_default": True}]


# ── A. THE GATE ──────────────────────────────────────────────────────────────────────────────────
def test_A1_a_map_whose_carrier_the_tenant_does_not_declare_is_not_the_tenants():
    """The reported defect, exactly: the Boost tenant must not be offered a Total carrier."""
    gate = U.maps_declared(HOUSE_MAPS, HOUSE_CARRIERS)
    assert [m["label"] for m in gate["maps"]] == ["Boost / VIP"]
    assert [d["label"] for d in gate["dropped"]] == ["Total / MA"]
    assert gate["declared"] == ["boost"]
    # The surface must be able to SAY why, not just show one row fewer.
    assert gate["dropped"][0]["reason"]


def test_A2_a_map_naming_a_live_carrier_row_is_kept_by_that_id():
    gate = U.maps_declared(OTHER_MAPS, OTHER_CARRIERS)
    assert [m["label"] for m in gate["maps"]] == ["Total / MA"]
    assert gate["dropped"] == []
    assert gate["matched_by"] == {"e5c6d456-e17e-476e-9b67-9d739beac9bd": "carrier_id"}


def test_A3_an_orphaned_id_is_kept_only_when_its_own_words_are_declared():
    """The house's Boost map names a carrier id that no longer exists, and the tenant still
    declares Boost — so the devices keep their carrier instead of falling to the unnamed row."""
    gate = U.maps_declared(HOUSE_MAPS, HOUSE_CARRIERS)
    kept = gate["maps"][0]
    assert gate["matched_by"][kept["carrier_id"]] == "declared_label"


def test_A4_nothing_declared_identifies_nothing():
    """No carrier row = no answer. Falling back to the maps would be one tenant's words answering
    for a tenant that never said them."""
    gate = U.maps_declared(HOUSE_MAPS, [])
    assert gate["maps"] == []
    assert len(gate["dropped"]) == 2
    assert gate["declared"] == []
    assert gate["nothing_declared"] is True


def test_A5_a_declaration_only_keeps_the_maps_whose_carrier_it_names():
    """Cross-tenant, at the fold: a declaration keeps a map only for the carrier it actually names.
    The house declares one carrier, so the other tenant's map is identified by neither clause.

    The pairing in the other direction is prevented a step earlier, not here: both reads are
    org-scoped, so one tenant's maps never reach another tenant's declaration at all. That is
    asserted against the real app in
    tests/integration/test_aging_carrier_is_declared_endpoint.py.
    """
    gate = U.maps_declared(OTHER_MAPS, HOUSE_CARRIERS)
    assert gate["maps"] == []
    assert gate["dropped"][0]["reason"] == U.DROP_NOT_DECLARED


def test_A6_the_policies_are_built_from_the_gated_maps_only():
    gate = U.maps_declared(HOUSE_MAPS, HOUSE_CARRIERS)
    pol = U.policies_from(gate["maps"])
    assert list(pol) == ["b6e6a2e2-4f5e-4fed-bd88-5203e59733ad"]
    # The 12-day window of a carrier this tenant does not have may not reach the ladder: it is the
    # shortest window on the screen, so it was printing as this tenant's own deadline.
    assert pol["b6e6a2e2-4f5e-4fed-bd88-5203e59733ad"]["sell_within_days"] == 60


# ── B. THE AGING CELL CARRIES ITS OWN "WITHIN THE WINDOW" ────────────────────────────────────────
_SHELF = [
    {"aging_bucket": A.BUCKET_FRESH, "owed_to_vip": 10.0},
    {"aging_bucket": A.BUCKET_FRESH, "owed_to_vip": 10.0},
    {"aging_bucket": A.BUCKET_WARN, "owed_to_vip": 5.0},
    {"aging_bucket": A.BUCKET_MISSED, "owed_to_vip": 7.0},
    {"aging_bucket": A.BUCKET_UNKNOWN, "owed_to_vip": 0.0},
]
_MAPS = [{"carrier_id": "c1", "label": "One", "sell_within_days": 60, "warn_after_days": 45}]


def test_B1_a_cell_states_how_many_devices_are_inside_the_window():
    fold = U.aging_by_carrier(_SHELF, U.policies_from(_MAPS), _MAPS)
    cell = fold["by_carrier"][0]
    assert cell["within_window"] == 3        # 2 fresh + 1 warning
    assert cell["devices"] == 5
    assert fold["within_window"] == 3


def test_B2_within_plus_past_plus_unjudged_accounts_for_every_device():
    """The arithmetic the owner's screenshot checks by eye: 863 within + 841 past = 1,704."""
    fold = U.aging_by_carrier(_SHELF, U.policies_from(_MAPS), _MAPS)
    cell = fold["by_carrier"][0]
    assert cell["within_window"] + cell[A.BUCKET_MISSED] + cell[A.BUCKET_UNKNOWN] == cell["devices"]


def test_B3_a_carrier_with_a_map_and_no_devices_reports_zero_not_nothing():
    fold = U.aging_by_carrier([], U.policies_from(_MAPS), _MAPS)
    assert fold["by_carrier"][0]["within_window"] == 0


# ── C. DEVICES WITH NO CARRIER ARE COUNTED PER DEVICE ────────────────────────────────────────────
def test_C1_every_unattributed_device_is_counted_not_just_the_first():
    """`devices_with_no_carrier` used to increment once per unattributed CELL — i.e. once, ever —
    so the prose quoting it reported one stray device however many there were."""
    # Two maps declaring the same feed = a real ambiguity, so neither carrier is attributed.
    two = [{"carrier_id": "c1", "label": "One", "unsold_source": U.SOURCE_TABLE},
           {"carrier_id": "c2", "label": "Two", "unsold_source": U.SOURCE_TABLE}]
    shelf = [{"aging_bucket": A.BUCKET_MISSED, "owed_to_vip": 1.0} for _ in range(7)]
    fold = U.aging_by_carrier(shelf, U.policies_from(two), two)
    assert fold["devices_with_no_carrier"] == 7


# ── D. A FAILED READ IS NOT A CONFIGURATION ANSWER ───────────────────────────────────────────────
# Found by the security pass on PR #779 before it merged. The gate's fail-soft path handed
# `maps_declared` an EMPTY carrier list when the read had merely FAILED, so the surface said "this
# company has not declared a carrier yet" and told the admin to go and add one — a false statement
# about their configuration, attributed to a transient read. The platform's own rule: an unreadable
# feed is not an empty one.
def test_D1_an_unreadable_declaration_says_so_and_never_blames_the_setup():
    gate = U.maps_declared(HOUSE_MAPS, [], declaration_read=False)
    assert gate["declaration_unreadable"] is True
    assert gate["nothing_declared"] is False, "nobody said nothing — we could not ask"
    assert all(d["reason"] == U.DROP_UNREADABLE for d in gate["dropped"])
    assert U.DROP_UNREADABLE != U.DROP_NOTHING_DECLARED


def test_D2_a_genuinely_empty_declaration_still_reads_as_nothing_declared():
    gate = U.maps_declared(HOUSE_MAPS, [])
    assert gate["nothing_declared"] is True and gate["declaration_unreadable"] is False
    assert all(d["reason"] == U.DROP_NOTHING_DECLARED for d in gate["dropped"])


def test_D3_an_unreadable_declaration_still_identifies_nothing():
    """The safe direction is kept: a failed read must not widen what is attributed."""
    assert U.maps_declared(HOUSE_MAPS, [], declaration_read=False)["maps"] == []


def test_D4_two_orphans_rescued_by_their_own_words_each_get_their_own_verdict():
    """`matched_by` was keyed on `carrier_id`, so two maps with no id collided on one entry."""
    orphans = [{"carrier_id": None, "label": "Shape One"}, {"carrier_id": "", "label": "Shape One"}]
    gate = U.maps_declared(orphans, [{"id": "live", "name": "Shape One", "code": "shape-one"}])
    assert len(gate["maps"]) == 2
    assert len(gate["matched_by"]) == 2
    assert set(gate["matched_by"].values()) == {U.MATCH_DECLARED_LABEL}
