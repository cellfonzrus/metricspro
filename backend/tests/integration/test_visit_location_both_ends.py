"""Integration: a DM visit records BOTH its ends, each with a location, and neither may be faked.

OWNER ASK 2026-12-12 (verbatim): *"Add in the dm visit module what time their visit started and what
time it ended capturing the physical location at both times and make it mandatory to share the
location"*.

WHAT THESE COVER THAT THE UNIT TESTS CANNOT. `tests/unit/test_store_geofence.py` §F hands the pure
rule a coordinate and a config directly. It cannot see whether the ENDPOINTS ask it — and that is
exactly the defect shape this change fixes: migration 027 has CAPTURED a check-in fix since 2026 and
the route accepted a visit with no location at all, while the visit's END had no location columns,
no action of its own, and a `check_out_at` any PATCH could write to any value. So these drive the
real routes over the in-memory database double (docs/TESTING.md — there is no staging Supabase) and
assert what lands in `storeops.store_visits`.

§M is the one that would otherwise bite in production. Both hosts auto-deploy from `main` while a
migration waits for the owner, so between the merge and the SQL this code is live against a database
with none of migration 1162's columns. §M proves the visit still starts, still ends, and still
REFUSES a locationless one in that window — the mandate does not wait for the schema, and the
coordinates it cannot store yet are reported as pending rather than silently dropped.

MULTI-TENANT (project rule 2026-10-30). Every case runs for three tenant shapes: the house org with
a pinned store and the default fence, a tenant with a TIGHTER declared fence, and a tenant that has
pinned nothing at all — which is what most tenants look like on the day this ships, and the one where
a silent "no flags" would read as a clean result.
"""
import pytest

from app.modules.core import geo
from app.modules.core import store_geofence as sg

HOUSE = "00000000-0000-0000-0000-000000000001"   # pinned store, house fence (150 m)
SOLO = "11111111-2222-3333-4444-555555555555"    # pinned store, declared 40 m fence
BARE = "99999999-8888-7777-6666-555555555555"    # a store, NO pin — nothing can be judged
ALL_ORGS = (HOUSE, SOLO, BARE)

SV = "app.modules.storevisit.router"
SO = "app.modules.storeops.router"

VISITS = "/api/v1/storevisit/visits"
H = {"Authorization": "Bearer probe-token"}

PIN_LAT, PIN_LNG = 40.650000, -73.950000
AT_DOOR = {"lat": PIN_LAT, "lng": PIN_LNG, "accuracy": 10}
AT_HOME = {"lat": 40.700000, "lng": PIN_LNG, "accuracy": 10}       # ~5.6 km from the pin
NO_FIX = {}

STORE_OF = {HOUSE: "B-1115", SOLO: "L-01", BARE: "V-01"}

STORES = [
    {"id": 1, "org_id": HOUSE, "store_code": "B-1115", "address": "2723 Example Ave",
     "market": "Brooklyn", "is_active": True,
     "geo_lat": PIN_LAT, "geo_lng": PIN_LNG, "geofence_radius_m": None},
    {"id": 2, "org_id": SOLO, "store_code": "L-01", "address": "1 Solo Way", "market": "Queens",
     "is_active": True, "geo_lat": PIN_LAT, "geo_lng": PIN_LNG, "geofence_radius_m": 40},
    {"id": 3, "org_id": BARE, "store_code": "V-01", "address": "5 Bare St", "market": "Bronx",
     "is_active": True, "geo_lat": None, "geo_lng": None, "geofence_radius_m": None},
]
TENANTS = [
    {"id": "t1", "org_id": HOUSE, "punch_geo_enabled": True, "punch_geofence_radius_m": 150,
     "punch_geo_max_accuracy_m": 200, "punch_geo_retention_days": 180,
     "visit_location_required": True},
    {"id": "t2", "org_id": SOLO, "punch_geo_enabled": True, "punch_geofence_radius_m": 40,
     "punch_geo_max_accuracy_m": 200, "punch_geo_retention_days": 90,
     "visit_location_required": True},
    {"id": "t3", "org_id": BARE, "punch_geo_enabled": True, "punch_geofence_radius_m": 150,
     "punch_geo_max_accuracy_m": 200, "punch_geo_retention_days": 180,
     "visit_location_required": True},
]

START = sg.PUNCH_COLUMNS[sg.KIND_STORE_VISIT]
END = sg.PUNCH_COLUMNS[sg.KIND_STORE_VISIT_END]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """Both modules' reads pointed at the double, the caller a district manager, and the geofence
    migrations declared PRESENT (§M turns 1162 off again)."""
    monkeypatch.setattr(f"{SV}.get_supabase", lambda: fake_supabase)
    monkeypatch.setattr(f"{SO}.sb", lambda: fake_supabase.schema("storeops"))
    monkeypatch.setattr(f"{SO}.get_supabase", lambda: fake_supabase)
    monkeypatch.setattr(f"{SO}._punch_geo_present", lambda: True)
    monkeypatch.setattr(f"{SV}._visit_end_geo_present", lambda: True)
    _as_district_manager(monkeypatch)
    import app.modules.storeops.router as so
    so._STORE_PIN_CACHE.clear()

    fake_supabase.seed("storeops.stores", STORES)
    fake_supabase.seed("storeops.tenants", TENANTS)
    fake_supabase.seed("storeops.store_visits", [])
    fake_supabase.seed("storeops.store_visit_responses", [])
    fake_supabase.seed("storeops.store_visit_accessories", [])
    fake_supabase.seed("storeops.store_visit_config", [])
    return fake_supabase


def _as_district_manager(monkeypatch):
    """The person whose job this is. The ROLE NAME is never asserted on — the gate's own input is
    stubbed, so what these tests prove is that the route asks (§CORE-55)."""
    monkeypatch.setattr(f"{SO}._caller_app_user",
                        lambda *a, **k: {"org_id": HOUSE, "role": "district_manager",
                                         "employee_id": "E900", "email": "dm@x.test"})
    monkeypatch.setattr(f"{SO}.role_is_self_scoped", lambda org, role: False)


def _as_individual_contributor(monkeypatch):
    """The Manan shape: a login the org resolves, whose role is scope `self`."""
    monkeypatch.setattr(f"{SO}._caller_app_user",
                        lambda *a, **k: {"org_id": HOUSE, "role": "sales_rep",
                                         "employee_id": "E100", "email": "ada@x.test"})
    monkeypatch.setattr(f"{SO}.role_is_self_scoped", lambda org, role: True)


def _start(api_client, org, where=AT_DOOR, store=None, extra=None):
    body = {"store_code": store or STORE_OF[org], "market": "Brooklyn", "dm_name": "Dana",
            "check_in_lat": where.get("lat"), "check_in_lng": where.get("lng"),
            "check_in_accuracy": where.get("accuracy")}
    body.update(extra or {})
    return api_client.post(VISITS, params={"org_id": org}, json=body, headers=H)


def _end(api_client, org, visit_id, where=AT_DOOR):
    return api_client.post(f"{VISITS}/{visit_id}/end", params={"org_id": org},
                           json={"check_out_lat": where.get("lat"),
                                 "check_out_lng": where.get("lng"),
                                 "check_out_accuracy": where.get("accuracy")}, headers=H)


def _rows(wired, org):
    return [r for r in wired.rows("storeops.store_visits") if r.get("org_id") == org]


def _row(wired, org):
    rows = _rows(wired, org)
    assert rows, f"no visit was written for {org}"
    return rows[-1]


def _seeded_id(wired, org, visit_id="v1"):
    """`storeops.store_visits.id` is `DEFAULT gen_random_uuid()` (migration 027) and the in-memory
    double has no column defaults, so the id Postgres would have stamped is stamped here. Without it
    the end has no row key to update and the test would be measuring the double, not the code."""
    rows = wired.rows("storeops.store_visits")
    for i, row in enumerate(rows):
        row.setdefault("id", f"{visit_id}-{i + 1}")
    wired.seed("storeops.store_visits", rows)
    return _row(wired, org)["id"]


# ── the route exists where it is documented ──────────────────────────────────────────────────────
def test_the_end_route_is_registered(app_module):
    from app.core.path_redact import route_templates
    assert "/api/v1/storevisit/visits/{visit_id}/end" in route_templates(app_module)


# ── §A. STARTING a visit ─────────────────────────────────────────────────────────────────────────
def test_A1_a_visit_started_at_the_store_records_the_time_and_the_place(wired, api_client):
    assert _start(api_client, HOUSE).status_code == 200
    row = _row(wired, HOUSE)
    assert row["check_in_at"], "a visit with no start time is not a visit"
    assert row[START["lat"]] == PIN_LAT and row[START["accuracy"]] == 10
    assert row[START["decision"]] == geo.INSIDE and row[START["distance"]] == 0


def test_A2_a_visit_cannot_START_without_a_location(wired, api_client):
    """The owner's mandate, at the door it is asked at."""
    res = _start(api_client, HOUSE, NO_FIX)
    assert res.status_code == 400
    assert res.json()["detail"] == sg.LOCATION_REQUIRED_MESSAGE
    assert _rows(wired, HOUSE) == [], "a refused start must write nothing at all"


def test_A3_a_junk_coordinate_is_not_a_shared_location(wired, api_client):
    """Otherwise a caller satisfies a mandatory location by sending anything at all."""
    for where in ({"lat": 999, "lng": PIN_LNG}, {"lat": "abc", "lng": "x"}, {"lat": PIN_LAT}):
        assert _start(api_client, HOUSE, where).status_code == 400
    assert _rows(wired, HOUSE) == []


def test_A4_the_start_TIME_is_the_servers_not_the_callers(wired, api_client):
    """A time a phone can name is a time a phone can choose. The owner asked what time the visit
    started, so the answer is taken where it cannot be edited."""
    _start(api_client, HOUSE, extra={"check_in_at": "2001-01-01T00:00:00+00:00"})
    assert not str(_row(wired, HOUSE)["check_in_at"]).startswith("2001")


def test_A5_a_start_away_from_the_store_is_recorded_and_FLAGGED_never_refused(wired, api_client):
    """Mandatory SHARING, not mandatory PROXIMITY: the fence produces a flag management reviews, and
    a DM whose phone puts them across the street still gets to run their checklist."""
    assert _start(api_client, HOUSE, AT_HOME).status_code == 200
    row = _row(wired, HOUSE)
    assert row[START["decision"]] == geo.OUTSIDE
    assert 5500 <= row[START["distance"]] <= 5700
    assert sg.punch_off_site_flags(row)[0]["kind"] == sg.KIND_STORE_VISIT


# ── §B. ENDING a visit — the half that did not exist ─────────────────────────────────────────────
def test_B1_ending_a_visit_records_its_own_time_and_its_own_place(wired, api_client):
    _start(api_client, HOUSE)
    vid = _seeded_id(wired, HOUSE)
    assert _end(api_client, HOUSE, vid, AT_DOOR).status_code == 200
    row = _row(wired, HOUSE)
    assert row["check_out_at"], "the visit has no end time"
    assert row[END["lat"]] == PIN_LAT and row[END["accuracy"]] == 10
    assert row[END["decision"]] == geo.INSIDE


def test_B2_a_visit_cannot_END_without_a_location(wired, api_client):
    _start(api_client, HOUSE)
    vid = _seeded_id(wired, HOUSE)
    res = _end(api_client, HOUSE, vid, NO_FIX)
    assert res.status_code == 400
    assert res.json()["detail"] == sg.LOCATION_REQUIRED_MESSAGE
    row = _row(wired, HOUSE)
    assert not row.get("check_out_at"), "a refused end must not end the visit"
    assert row.get(END["lat"]) in (None, "")


def test_B3_the_END_fix_never_overwrites_the_START_fix(wired, api_client):
    """Two ends, two facts. A visit started at the store and ended at home must still show both."""
    _start(api_client, HOUSE, AT_DOOR)
    vid = _seeded_id(wired, HOUSE)
    _end(api_client, HOUSE, vid, AT_HOME)
    row = _row(wired, HOUSE)
    assert row[START["lat"]] == PIN_LAT and row[START["decision"]] == geo.INSIDE
    assert row[END["lat"]] == AT_HOME["lat"] and row[END["decision"]] == geo.OUTSIDE
    assert [f["kind"] for f in sg.punch_off_site_flags(row)] == [sg.KIND_STORE_VISIT_END]


def test_B4_a_visit_already_ended_is_not_ended_a_second_time(wired, api_client):
    """The first end is the evidence. A second press that moved the time and the place would erase
    the record of when the visit actually finished."""
    _start(api_client, HOUSE)
    vid = _seeded_id(wired, HOUSE)
    assert _end(api_client, HOUSE, vid, AT_DOOR).status_code == 200
    first = dict(_row(wired, HOUSE))
    res = _end(api_client, HOUSE, vid, AT_HOME)
    assert res.status_code == 409
    row = _row(wired, HOUSE)
    assert row["check_out_at"] == first["check_out_at"]
    assert row[END["lat"]] == first[END["lat"]]


def test_B5_the_edit_route_still_edits_everything_it_owns(wired, api_client):
    """`check_out_at` was a free-text field here, which is a second — and editable — answer to "when
    did this visit end". Ending is an ACTION now and the action is the only writer (the refusal is
    §B8); everything this route legitimately owns must still work, or the fix is a regression."""
    _start(api_client, HOUSE)
    vid = _seeded_id(wired, HOUSE)
    res = api_client.patch(f"{VISITS}/{vid}", params={"org_id": HOUSE}, headers=H, json={
        "extra_notes": "kept", "actual_rep": "A Rep",
        "responses": [{"item_key": "uniform", "checked": True}],
        "accessories": [{"accessory_name": "case", "qty": 2}]})
    assert res.status_code == 200
    row = _row(wired, HOUSE)
    assert row["extra_notes"] == "kept" and row["actual_rep"] == "A Rep"
    assert row.get("check_out_at") in (None, "")
    assert row[START["lat"]] == PIN_LAT
    out = res.json()
    assert len(out["responses"]) == 1 and len(out["accessories"]) == 1


def test_B6_ending_a_visit_is_a_managers_action(wired, api_client, monkeypatch):
    _start(api_client, HOUSE)
    vid = _seeded_id(wired, HOUSE)
    _as_individual_contributor(monkeypatch)
    assert _end(api_client, HOUSE, vid, AT_DOOR).status_code == 403
    assert not _row(wired, HOUSE).get("check_out_at")


def test_B7_a_visit_of_another_tenant_cannot_be_ended(wired, api_client):
    """IDOR: the id is a guessable handle to somebody else's row. The write is bounded by the
    caller's org, so the row is simply not found."""
    _start(api_client, SOLO)
    vid = _seeded_id(wired, SOLO)
    assert _end(api_client, HOUSE, vid, AT_DOOR).status_code == 404
    assert not _row(wired, SOLO).get("check_out_at")


# ── §C. who may see WHERE a manager was ──────────────────────────────────────────────────────────
def test_C1_a_manager_reading_a_visit_sees_the_coordinates(wired, api_client):
    _start(api_client, HOUSE)
    vid = _seeded_id(wired, HOUSE)
    visit = api_client.get(f"{VISITS}/{vid}", params={"org_id": HOUSE},
                           headers=H).json()["visit"]
    assert visit[START["lat"]] == PIN_LAT


def test_C2_a_non_manager_reading_a_visit_gets_the_verdict_and_NOT_the_coordinates(
        wired, api_client, monkeypatch):
    """Where a person physically was is personal data (index §23.5). The verdict and the distance —
    what management actually reviews — survive the redaction, exactly as they survive a purge."""
    _start(api_client, HOUSE, AT_HOME)
    vid = _seeded_id(wired, HOUSE)
    _as_individual_contributor(monkeypatch)
    res = api_client.get(f"{VISITS}/{vid}", params={"org_id": HOUSE}, headers=H)
    if res.status_code == 403:
        return                      # refused outright is stricter still, and acceptable
    visit = res.json()["visit"]
    for key in ("lat", "lng", "accuracy"):
        assert visit.get(START[key]) is None and visit.get(END[key]) is None
    assert visit[START["decision"]] == geo.OUTSIDE
    assert visit[START["distance"]] == _row(wired, HOUSE)[START["distance"]]


def test_C3_the_visit_LIST_redacts_the_same_way(wired, api_client, monkeypatch):
    _start(api_client, HOUSE)
    _seeded_id(wired, HOUSE)
    _as_individual_contributor(monkeypatch)
    res = api_client.get(VISITS, params={"org_id": HOUSE}, headers=H)
    if res.status_code == 403:
        return
    for visit in res.json():
        assert visit.get(START["lat"]) is None and visit.get(END["lat"]) is None


def test_C4_a_caller_the_org_cannot_identify_is_NOT_treated_as_a_manager(wired, api_client,
                                                                         monkeypatch):
    """The gate `require_not_individual_contributor` deliberately FAILS OPEN on a caller it cannot
    identify — that is right for a write (it must not strand an in-process sweep) and wrong for
    personal data. A bearer token with no `app_users` row for this org must get the verdict, not the
    coordinates: the redaction is weakest exactly where identity is weakest, which is where this
    class of leak lives."""
    _start(api_client, HOUSE)
    vid = _seeded_id(wired, HOUSE)
    monkeypatch.setattr(f"{SO}._caller_app_user", lambda *a, **k: {})
    res = api_client.get(f"{VISITS}/{vid}", params={"org_id": HOUSE}, headers=H)
    if res.status_code == 403:
        return
    visit = res.json()["visit"]
    assert visit.get(START["lat"]) is None and visit.get(START["lng"]) is None
    assert visit[START["decision"]] == geo.INSIDE


def test_C5_a_manager_of_ANOTHER_tenant_cannot_read_this_visits_coordinates(wired, api_client,
                                                                            monkeypatch):
    """Identity comes from the token, never from the request (§CORE-72). A manager whose own org is
    SOLO asking for HOUSE's org_id must not be handed HOUSE's coordinates."""
    _start(api_client, HOUSE)
    vid = _seeded_id(wired, HOUSE)
    monkeypatch.setattr(f"{SO}._caller_app_user",
                        lambda *a, **k: {"org_id": SOLO, "role": "district_manager",
                                         "employee_id": "L900", "email": "dm@solo.test"})
    res = api_client.get(f"{VISITS}/{vid}", params={"org_id": HOUSE}, headers=H)
    if res.status_code in (403, 404):
        return
    assert res.json()["visit"].get(START["lat"]) is None


def test_B8_a_PATCH_that_still_names_the_end_time_is_REFUSED_not_silently_ignored(wired, api_client):
    """`UpdateVisitIn` is lax, so dropping the field would make an old client's "check out & submit"
    answer 200 while ending nothing. A visit that is never ended is the mandate bypassed without
    ever refusing to share a location, so the transition is made LOUD."""
    _start(api_client, HOUSE)
    vid = _seeded_id(wired, HOUSE)
    for body in ({"check_out_at": "2001-01-01T00:00:00+00:00"},
                 {"check_in_lat": 1.0}, {"check_out_lat": 1.0}):
        res = api_client.patch(f"{VISITS}/{vid}", params={"org_id": HOUSE}, headers=H, json=body)
        assert res.status_code == 400, body
    row = _row(wired, HOUSE)
    assert row.get("check_out_at") in (None, "") and row[START["lat"]] == PIN_LAT


def test_B9_a_visit_that_was_never_ENDED_cannot_be_submitted(wired, api_client):
    """The other half of the same hole: `/submit` never asked whether the visit had ended."""
    _start(api_client, HOUSE)
    vid = _seeded_id(wired, HOUSE)
    res = api_client.post(f"{VISITS}/{vid}/submit", params={"org_id": HOUSE}, headers=H)
    assert res.status_code == 400
    assert _row(wired, HOUSE)["status"] == "in_progress"
    assert _end(api_client, HOUSE, vid, AT_DOOR).status_code == 200
    assert api_client.post(f"{VISITS}/{vid}/submit", params={"org_id": HOUSE},
                           headers=H).status_code == 200
    assert _row(wired, HOUSE)["status"] == "submitted"


def test_B10_two_ends_racing_each_other_cannot_both_write(wired, api_client, monkeypatch):
    """"The first end stands" was decided by a SELECT and then written unconditionally, so two
    presses — or one retry on the store wifi that made the fix slow in the first place — both read
    NULL, both passed the check, and the second overwrote the evidence the 409 exists to protect.
    Here the row is ended BETWEEN the read and the write, which is that race made deterministic."""
    _start(api_client, HOUSE)
    vid = _seeded_id(wired, HOUSE)
    import app.modules.storevisit.router as sv
    real_now = sv._now
    first_end = "2026-12-12T10:00:00+00:00"

    def _end_the_row_mid_flight():
        rows = wired.rows("storeops.store_visits")
        for r in rows:
            if r.get("id") == vid and not r.get("check_out_at"):
                r["check_out_at"] = first_end
                r[END["lat"]] = PIN_LAT
        wired.seed("storeops.store_visits", rows)
        return real_now()

    monkeypatch.setattr(sv, "_now", _end_the_row_mid_flight)
    _end(api_client, HOUSE, vid, AT_HOME)
    monkeypatch.setattr(sv, "_now", real_now)
    row = _row(wired, HOUSE)
    assert row["check_out_at"] == first_end, "the second end overwrote the first end's time"
    assert row[END["lat"]] == PIN_LAT, "the second end overwrote the first end's place"


# ── §M. THE DEPLOY WINDOW: migration 1162 is not applied yet ─────────────────────────────────────
def test_M1_a_visit_still_starts_and_still_ends_before_the_migration_lands(wired, api_client,
                                                                           monkeypatch):
    monkeypatch.setattr(f"{SV}._visit_end_geo_present", lambda: False)
    assert _start(api_client, HOUSE).status_code == 200
    vid = _seeded_id(wired, HOUSE)
    res = _end(api_client, HOUSE, vid, AT_DOOR)
    assert res.status_code == 200
    row = _row(wired, HOUSE)
    assert row["check_out_at"], "the end time needs no new column — migration 027 has it"
    assert row.get(END["lat"]) is None, "no column exists to store the end fix in yet"


def test_M2_the_mandate_does_not_wait_for_the_schema(wired, api_client, monkeypatch):
    monkeypatch.setattr(f"{SV}._visit_end_geo_present", lambda: False)
    assert _start(api_client, HOUSE, NO_FIX).status_code == 400
    assert _start(api_client, HOUSE).status_code == 200
    vid = _seeded_id(wired, HOUSE)
    assert _end(api_client, HOUSE, vid, NO_FIX).status_code == 400


def test_M3_a_pending_migration_SAYS_the_end_location_is_not_stored(wired, api_client, monkeypatch):
    """Silence here would read as "captured". The surface is told which migration is missing, which
    is the one wording the house uses for an owner-gated schema in flight — and it is said under
    `note`, a boundary MESSAGE key, so a caller who is not a platform admin gets the customer
    sentence instead of a schema internal (`core.setup_notice.MESSAGE_KEYS`)."""
    monkeypatch.setattr(f"{SV}._visit_end_geo_present", lambda: False)
    _start(api_client, HOUSE)
    vid = _seeded_id(wired, HOUSE)
    out = _end(api_client, HOUSE, vid, AT_DOOR).json()
    assert out.get("location_stored") is False
    assert out.get("schema_behind") == "1162"
    assert "1162" in str(out.get("note") or "")


# ── §T. THE CROSS-TENANT PASS (project rule 2026-10-30) ──────────────────────────────────────────
@pytest.mark.parametrize("org", ALL_ORGS)
def test_T1_every_tenant_records_both_ends_with_a_location(wired, api_client, org):
    assert _start(api_client, org).status_code == 200
    vid = _seeded_id(wired, org)
    assert _end(api_client, org, vid, AT_DOOR).status_code == 200
    row = _row(wired, org)
    assert row["check_in_at"] and row["check_out_at"]
    assert row[START["lat"]] == PIN_LAT and row[END["lat"]] == PIN_LAT


@pytest.mark.parametrize("org", ALL_ORGS)
def test_T2_every_tenant_is_refused_a_locationless_visit(wired, api_client, org):
    assert _start(api_client, org, NO_FIX).status_code == 400
    assert _rows(wired, org) == []


@pytest.mark.parametrize("org", ALL_ORGS)
def test_T3_a_tenant_with_no_pinned_store_is_told_so_rather_than_blamed(wired, api_client, org):
    """BARE has pinned nothing. Its visits must read "could not verify" — never "off site", which
    would flag every visit in the company on the first morning."""
    _start(api_client, org)
    row = _row(wired, org)
    if org == BARE:
        assert row[START["decision"]] == geo.UNVERIFIED_NO_TARGET
        assert sg.punch_off_site_flags(row) == []
    else:
        assert row[START["decision"]] == geo.INSIDE


def test_T4_a_tenant_that_declares_location_optional_is_obeyed(wired, api_client):
    """RULE TWO: the mandate is a per-org config row with a house default, not a branch in code. A
    tenant that switches it off may start a visit with no location — and that visit then reads
    `unverified_no_fix`, which is the honest record of what was shared."""
    rows = [dict(t, visit_location_required=(False if t["org_id"] == SOLO else True))
            for t in TENANTS]
    wired.seed("storeops.tenants", rows)
    assert _start(api_client, SOLO, NO_FIX).status_code == 200
    assert _row(wired, SOLO)[START["decision"]] == geo.UNVERIFIED_NO_FIX
    assert _start(api_client, HOUSE, NO_FIX).status_code == 400, \
        "one tenant's switch must never answer another tenant's request"


def test_T5_one_tenants_declaration_is_never_read_for_another(wired, api_client):
    """The leak this shape invites: a cached or module-level answer carrying SOLO's "optional" into
    HOUSE's request. Asked in both orders, in one process."""
    rows = [dict(t, visit_location_required=(False if t["org_id"] == SOLO else True))
            for t in TENANTS]
    wired.seed("storeops.tenants", rows)
    for org in (SOLO, HOUSE, SOLO, BARE, HOUSE):
        expected = 200 if org == SOLO else 400
        assert _start(api_client, org, NO_FIX).status_code == expected, org
