"""Integration: a Google match at a DIFFERENT door is refused, and nothing about it is cached.

Index §STOREOPS-20. Found live 2026-12-16 on house store B-3565.

The unit proof shows the guard can tell Manhattan's 3565 Broadway from Cleveland's 6542 Broadway
Ave. Only the wiring can show that the guard is actually ASKED on the resolution path, and that a
refusal costs the store its rating rather than giving it somebody else's: the live defect cached
place `ChIJZwCcWtP7MIgREf3DBWBacuQ` — "Broadway Wireless", inside a liquor store in Ohio — against
B-3565 and printed its 4.9 over 111 reviews on the Reviews page as this store's own figure.

So this exercises the REAL `text_search_place` (Google's HTTP call monkeypatched at `requests.post`,
one layer lower than the sweep tests patch) and the REAL `sweep_store` over seeded rows.

No network: `conftest.py` blocks outbound sockets and the one HTTP call is monkeypatched.
"""
import pytest

from app.modules.storeops import google_reviews as gr

HOUSE = "00000000-0000-0000-0000-000000000001"

#: Exactly what the Places API returned for B-3565 at 2026-12-16 11:00Z, field for field.
CLEVELAND = {"places": [{
    "id": "ChIJZwCcWtP7MIgREf3DBWBacuQ",
    "formattedAddress": "inside Key Beverage and Liquor, 6542 Broadway Ave, Cleveland, OH 44105, USA",
    "displayName": {"text": "Broadway Wireless"},
}]}
#: The same shape for the store's real door.
MANHATTAN = {"places": [{
    "id": "ChIJ_manhattan_",
    "formattedAddress": "3565 Broadway, New York, NY 10031, USA",
    "displayName": {"text": "Boost Mobile"},
}]}


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


@pytest.fixture
def google(monkeypatch):
    """Google's one HTTP call, answering whatever the test queues, and recording what was asked."""
    state = {"payload": CLEVELAND, "calls": []}

    def _post(url, json=None, headers=None, timeout=15):
        state["calls"].append((json or {}).get("textQuery"))
        return _Resp(state["payload"])

    monkeypatch.setattr(gr.requests, "post", _post)
    monkeypatch.setattr(gr, "place_details",
                        lambda place_id, api_key, timeout=15: {"rating": 4.9, "review_count": 111,
                                                               "reviews": []})
    return state


@pytest.fixture
def wired(fake_supabase):
    fake_supabase.seed("storeops.stores", [
        {"org_id": HOUSE, "store_code": "B-3565",
         "address": "3565 Broadway, New York, NY 10031", "is_active": True}])
    fake_supabase.seed("commcalc.store_mapping", [])
    fake_supabase.seed("storeops.google_review_config", [
        {"org_id": HOUSE, "enabled": True, "api_key": "k", "target_default": 4.7,
         "notify_on_new_reviews": False, "lookback_days": 30, "search_brand": "wireless store"}])
    for t in ("storeops.employees", "storeops.google_review_store",
              "storeops.google_review_snapshot", "storeops.google_review_item",
              "storeops.action_plan"):
        fake_supabase.seed(t, [])
    return fake_supabase


def _sweep(fake):
    return gr.sweep_org(fake.schema("storeops"), HOUSE)["stores"][0]


def test_the_resolution_path_refuses_the_other_door(google):
    """The REAL text_search_place, over the REAL payload production received."""
    with pytest.raises(RuntimeError) as err:
        gr.text_search_place("3565 Broadway, New York, NY 10031", "k", brand="wireless store")
    assert "6542 Broadway Ave" in str(err.value), "the refusal names what Google actually answered"


def test_the_sweep_reports_the_refusal_and_caches_nothing(google, wired):
    row = _sweep(wired)
    assert row["ok"] is False
    assert "6542 Broadway Ave" in (row["error"] or "")
    assert wired.rows("storeops.google_review_store") == [], \
        "a place at another door must never be cached against this store"
    assert wired.rows("storeops.google_review_snapshot") == [], \
        "and no rating of anyone else's is stored as this store's"


def test_the_real_door_is_accepted_and_cached(google, wired):
    """The positive control: the same wiring, the same store, Google's honest answer."""
    google["payload"] = MANHATTAN
    row = _sweep(wired)
    assert row["ok"] is True, row.get("error")
    cached = wired.rows("storeops.google_review_store")
    assert len(cached) == 1 and cached[0]["place_id"] == "ChIJ_manhattan_"
    assert cached[0]["place_id_source"] == "auto"
    snaps = wired.rows("storeops.google_review_snapshot")
    assert len(snaps) == 1 and float(snaps[0]["rating"]) == 4.9


def test_the_complete_address_is_what_reaches_google(google, wired):
    """The city and state the owner supplied are part of the question asked, not decoration: without
    them the search drifts, which is how the Cleveland match happened in the first place."""
    _sweep(wired)
    assert google["calls"] == ["wireless store 3565 Broadway, New York, NY 10031"]
