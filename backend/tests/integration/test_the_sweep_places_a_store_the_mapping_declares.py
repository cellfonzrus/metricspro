"""Integration: the Google Reviews sweep places every store the org has declared an address for.

Index §STOREOPS-20. Owner report 2026-12-14 — *"why is only 1 store shwoing google reviews 1115 and
not anytother in cellfonz rus"*.

THE DEFECT, as production reported it that morning at 11:00Z (read live, read-only):

    google_review_sweep_config.last_detail (house org)  ->  "OK — 2/29 store(s) · 27 error(s) —
        No place_id cached and no store address to auto-resolve | …"
    google_review_sweep_config.last_detail (tenant 2)   ->  "OK — 19/20 store(s) · 1 error(s) — …"

27 of the house org's 29 roster rows carry no `storeops.stores.address`, and the sweep looked each
store up on Google from that column alone. Every one of those 27 addresses was already declared by
the org in `commcalc.store_mapping.store_address` — the column every money path in the platform
already keys on. So the stores were placeable all along and the sweep never asked.

WHAT ONLY THE WIRING CAN PROVE, and so is here rather than in the DB-free proof:

  · the sweep reads the DECLARATIONS at all — the unit proof can only show that the home answers
    when handed an index; this shows the sweep builds one and hands it over;
  · ONE declaration read for a whole org, not one per store (a 29-store sweep must not become 29
    extra round trips — project memory, "a read has a request budget");
  · a store nothing declares is REPORTED with the home's own sentence, never silently skipped and
    never sent to Google as a bare store code;
  · ★ EVERY TENANT ★ (owner directive 2026-10-30): a second org's stores resolve from that org's
    own declarations, and neither org's declarations reach the other's stores;
  · a MANUALLY pinned Place ID still wins and costs no lookup at all — the escape hatch an operator
    uses for a store whose address Google reads as a neighbour's door.

No network: `conftest.py` blocks outbound sockets, and the two Google calls are monkeypatched, so
what is exercised is the sweep's own decision-making over rows this test seeded.
"""
import pytest

from app.modules.storeops import google_reviews as gr

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "ba084e25-adcf-4d4d-9cc5-d3728775513f"

#: Roster rows in the shape production actually holds: one address, the rest blank.
ROSTER = [
    {"org_id": HOUSE, "store_code": "B-1115", "address": "1115 Liberty Ave", "is_active": True},
    {"org_id": HOUSE, "store_code": "B-103", "address": None, "is_active": True},
    {"org_id": HOUSE, "store_code": "B-509", "address": "", "is_active": True},
    {"org_id": HOUSE, "store_code": "B-NOTHING", "address": None, "is_active": True},
    {"org_id": OTHER, "store_code": "Graham", "address": None, "is_active": True},
]
#: What each org declares, and has declared all along.
MAPPING = [
    {"org_id": HOUSE, "store_code": "B-1115", "store_address": "1115 Liberty Ave"},
    {"org_id": HOUSE, "store_code": "B-103", "store_address": "103 Fulton Ave"},
    {"org_id": HOUSE, "store_code": "B-509", "store_address": "509 Nostrand Ave"},
    {"org_id": OTHER, "store_code": "Graham", "store_address": "64 Graham Ave Brooklyn"},
]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """The real sweep over seeded rows, with Google's two calls recorded instead of made."""
    asked = []

    def _search(address, api_key, timeout=15, brand=None):
        asked.append(address)
        return {"place_id": f"place::{address}", "formatted_address": address,
                "display_name": "A Store", "looks_like_address": False}

    def _details(place_id, api_key, timeout=15):
        return {"rating": 4.9, "review_count": 12, "reviews": []}

    monkeypatch.setattr(gr, "text_search_place", _search)
    monkeypatch.setattr(gr, "place_details", _details)
    fake_supabase.seed("storeops.stores", list(ROSTER))
    fake_supabase.seed("commcalc.store_mapping", list(MAPPING))
    fake_supabase.seed("storeops.google_review_config", [
        {"org_id": org, "enabled": True, "api_key": "k", "target_default": 4.7,
         "notify_on_new_reviews": False, "lookback_days": 30, "search_brand": "wireless store"}
        for org in (HOUSE, OTHER)])
    fake_supabase.seed("storeops.employees", [])
    fake_supabase.seed("storeops.google_review_store", [])
    fake_supabase.seed("storeops.google_review_snapshot", [])
    fake_supabase.seed("storeops.google_review_item", [])
    fake_supabase.seed("storeops.action_plan", [])
    return fake_supabase, asked


def sweep(fake, org):
    """The sweep as the cron door runs it: the caller's client is storeops-scoped."""
    return gr.sweep_org(fake.schema("storeops"), org)


def by_code(res):
    return {r["store_code"]: r for r in res["stores"]}


def test_the_stores_the_mapping_declares_are_placed(wired):
    fake, asked = wired
    rows = by_code(sweep(fake, HOUSE))
    assert rows["B-103"]["ok"] is True, rows["B-103"]["error"]
    assert rows["B-509"]["ok"] is True, rows["B-509"]["error"]
    assert "103 Fulton Ave" in asked and "509 Nostrand Ave" in asked, \
        "the declared address is what reached Google, not a bare store code"


def test_the_store_that_already_worked_still_works(wired):
    fake, asked = wired
    assert by_code(sweep(fake, HOUSE))["B-1115"]["ok"] is True
    assert "1115 Liberty Ave" in asked


def test_a_store_nobody_declares_is_reported_not_skipped(wired):
    fake, asked = wired
    row = by_code(sweep(fake, HOUSE))["B-NOTHING"]
    assert row["ok"] is False
    assert row["error"] and "declared" in row["error"].lower(), \
        "the refusal names the case and what to do about it"
    assert not any(a.startswith("B-NOTHING") for a in asked), \
        "a store code must never be sent to Google as if it were an address"


def test_the_declarations_are_read_once_for_the_whole_org(wired, monkeypatch):
    """A 29-store sweep must not become 29 extra round trips (the read budget)."""
    fake, _asked = wired
    reads = []
    real = gr._spa.address_index
    monkeypatch.setattr(gr._spa, "address_index",
                        lambda client, org_id: (reads.append(org_id), real(client, org_id))[1])
    res = sweep(fake, HOUSE)
    assert len(res["stores"]) == 4, "all four house stores were swept"
    assert reads == [HOUSE], "one declaration read per sweep, not one per store"


def test_every_tenant_is_placed_from_its_own_declarations(wired):
    """Owner directive 2026-10-30 — the feature is not finished until it works for every tenant."""
    fake, asked = wired
    assert by_code(sweep(fake, OTHER))["Graham"]["ok"] is True
    assert "64 Graham Ave Brooklyn" in asked


def test_one_tenants_declaration_never_places_anothers_store(wired):
    fake, asked = wired
    sweep(fake, OTHER)
    assert "103 Fulton Ave" not in asked, "the house org's declarations are not the other org's"
    assert by_code(sweep(fake, OTHER)).keys() == {"Graham"}, \
        "a sweep sees only its own org's stores"


def test_a_manually_pinned_place_id_still_wins_and_costs_no_lookup(wired):
    fake, asked = wired
    fake.seed("storeops.google_review_store", [
        {"org_id": HOUSE, "store_code": "B-NOTHING", "place_id": "pinned-by-hand",
         "place_id_source": "manual"}])
    row = by_code(sweep(fake, HOUSE))["B-NOTHING"]
    assert row["ok"] is True, "a hand-pinned store needs no address at all"
    assert not any("B-NOTHING" in a for a in asked)
