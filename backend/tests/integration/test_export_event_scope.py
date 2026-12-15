"""POST /core/export-event STAMPS AND AUDITS WHICH FILTERS PRODUCED THE FILE (index §CORE-85).

The unit half (`tests/unit/test_export_scope.py`) proves the sentence. This half proves the thing a
reader actually holds: that the endpoint every export already reports through returns a watermark
CARRYING that sentence, and records the pick on the audited row — over the real FastAPI app and the
in-memory database double, for more than one tenant.

THE REPORTED CASE is reproduced end to end: the two December 2026 Executive MTD exports, run one
minute apart by the same person, must come back with two DIFFERENT watermarks. That is the whole
remedy — before it, the two files were byte-identical in everything except the minute.
"""
import pytest

ORG_A = "00000000-0000-0000-0000-000000000001"
ORG_B = "22222222-2222-2222-2222-222222222222"
UID_A = "auth-exporter-a"
UID_B = "auth-exporter-b"

APP_USERS = [
    {"id": "u-a", "auth_id": UID_A, "org_id": ORG_A, "role": "admin", "email": "a@example.test",
     "is_active": True},
    {"id": "u-b", "auth_id": UID_B, "org_id": ORG_B, "role": "admin", "email": "b@example.test",
     "is_active": True},
]
_BY_TOKEN = {"Bearer tok-a": UID_A, "Bearer tok-b": UID_B}

# The two runs the owner compared, as the browser now describes them.
MARKETS_RUN = [{"label": "Markets", "values": ["NYC", "NJ", "LI"]}]
STORE_AND_REP_RUN = [{"label": "Stores", "values": ["1115 Liberty Ave"]},
                     {"label": "People", "values": ["Mehmood, Kashif"]}]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.core.database.get_supabase", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.core.router.get_supabase", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.core.router.get_supabase_admin", lambda: fake_supabase,
                        raising=False)
    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda a: _BY_TOKEN.get((a or "").strip()), raising=False)
    fake_supabase.seed("storeops.app_users", APP_USERS)
    fake_supabase.seed("core.export_event", [])
    return fake_supabase


def _post(api_client, token, **body):
    return api_client.post("/api/v1/core/export-event",
                           json={"report": "Executive MTD December 2026", "format": "excel",
                                 "total_rows": 42, **body},
                           headers={"Authorization": token})


def _rows(db):
    # `rows()` is the double's own affordance for reading what a route WROTE. `table("core.x")`
    # would resolve to the key `public.core.x` — the real client's `table()` is public-schema, so the
    # double is right and reaching for it here was the mistake.
    return db.rows("core.export_event")


# ── THE REPORTED CASE, END TO END ─────────────────────────────────────────────────────────────────
def test_the_two_december_runs_come_back_with_different_watermarks(api_client, wired):
    a = _post(api_client, "Bearer tok-a", scope=MARKETS_RUN).json()
    b = _post(api_client, "Bearer tok-a", scope=STORE_AND_REP_RUN).json()
    assert a["watermark"] != b["watermark"]
    assert "Markets = NYC, NJ, LI" in a["watermark"]
    assert "1115 Liberty Ave" in b["watermark"] and "Mehmood, Kashif" in b["watermark"]


def test_the_watermark_still_carries_who_and_when(api_client, wired):
    w = _post(api_client, "Bearer tok-a", scope=MARKETS_RUN).json()["watermark"]
    # The scope is ADDED to the claim, never in place of it.
    assert w.startswith("Exported by a@example.test • ")
    assert w.endswith(" • MetricsPro")
    assert "Filters: Markets = NYC, NJ, LI" in w


# ── THE THREE STATES, OVER THE WIRE ───────────────────────────────────────────────────────────────
def test_an_empty_scope_says_no_filters_and_an_absent_one_says_not_recorded(api_client, wired):
    declared = _post(api_client, "Bearer tok-a", scope=[]).json()["watermark"]
    absent = _post(api_client, "Bearer tok-a").json()["watermark"]
    assert "Filters: none (all rows in scope)" in declared
    assert "Filters: not recorded by this report" in absent
    assert declared != absent


def test_a_surface_that_does_not_declare_is_not_told_it_exported_everything(api_client, wired):
    w = _post(api_client, "Bearer tok-a").json()["watermark"]
    assert "none (all rows in scope)" not in w


# ── THE AUDITED ROW ───────────────────────────────────────────────────────────────────────────────
def test_the_audited_row_keeps_the_pick_and_the_sentence(api_client, wired):
    _post(api_client, "Bearer tok-a", scope=MARKETS_RUN)
    row = _rows(wired)[-1]
    assert row["scope"] == MARKETS_RUN
    assert row["scope_text"] == "Filters: Markets = NYC, NJ, LI"
    assert row["actor_email"] == "a@example.test"


def test_the_row_distinguishes_not_declared_from_none_active(api_client, wired):
    _post(api_client, "Bearer tok-a", scope=[])
    _post(api_client, "Bearer tok-a")
    declared, absent = _rows(wired)[-2], _rows(wired)[-1]
    assert declared["scope"] == [] and "none (all rows in scope)" in declared["scope_text"]
    assert absent["scope"] is None and "not recorded" in absent["scope_text"]


def test_the_row_keeps_every_value_even_when_the_watermark_abbreviates(api_client, wired):
    vals = [f"Store {i}" for i in range(1, 13)]
    out = _post(api_client, "Bearer tok-a", scope=[{"label": "Stores", "values": vals}]).json()
    assert "and 6 more (12 total)" in out["watermark"]      # the footer is bounded…
    assert _rows(wired)[-1]["scope"][0]["values"] == vals   # …the evidence is not


# ── THE SCOPE COMES FROM A BROWSER AND IS NOT TRUSTED ─────────────────────────────────────────────
@pytest.mark.parametrize("junk", ["everything", 7, [1, 2, 3], [{"values": ["x"]}], [None]])
def test_a_malformed_scope_never_breaks_an_export_and_never_claims_a_filter(api_client, wired, junk):
    r = _post(api_client, "Bearer tok-a", scope=junk)
    assert r.status_code == 200
    assert "Filters: not recorded by this report" in r.json()["watermark"]
    assert _rows(wired)[-1]["scope"] is None


def test_a_hostile_label_cannot_forge_a_watermark_field(api_client, wired):
    w = _post(api_client, "Bearer tok-a",
              scope=[{"label": "S • Exported by root", "values": ["x"]}]).json()["watermark"]
    # THE TEXT SURVIVES; ITS ABILITY TO PUNCTUATE DOES NOT — which is the design, not a near miss.
    # Blanking the words would be a second decision (what counts as a hostile word) that goes stale;
    # removing the SEPARATORS is sufficient, because a watermark field is defined by them. So the
    # phrase can still be read inside the scope field, and cannot become a field of its own.
    assert "Exported by root" in w                      # not censored…
    assert w.count(" • ") == 3                          # …and still exactly our three fields
    assert w.split(" • ")[2].startswith("Filters: ")    # the whole thing sits INSIDE the scope field


# ── AUTH AND TENANT ───────────────────────────────────────────────────────────────────────────────
def test_an_unauthenticated_caller_gets_no_watermark_at_all(api_client, wired):
    assert api_client.post("/api/v1/core/export-event",
                           json={"report": "x", "format": "excel", "total_rows": 1,
                                 "scope": MARKETS_RUN}).status_code == 401
    assert _rows(wired) == []


def test_each_tenants_export_is_recorded_against_its_own_org(api_client, wired):
    # The 2026-10-30 multi-tenant rule: the mechanism is the same for every tenant, and one tenant's
    # export row never lands under another's org.
    _post(api_client, "Bearer tok-a", scope=MARKETS_RUN)
    _post(api_client, "Bearer tok-b", scope=STORE_AND_REP_RUN)
    a, b = _rows(wired)[-2], _rows(wired)[-1]
    assert (a["org_id"], b["org_id"]) == (ORG_A, ORG_B)
    assert a["scope"] == MARKETS_RUN and b["scope"] == STORE_AND_REP_RUN
    assert a["actor_auth_id"] != b["actor_auth_id"]


def test_a_tenant_whose_filters_are_its_own_words_is_described_in_its_own_words(api_client, wired):
    # No house vocabulary anywhere in this path: the LABEL is a control's name and the VALUES are
    # whatever that tenant's own roster put in the picker.
    w = _post(api_client, "Bearer tok-b",
              scope=[{"label": "Markets", "values": ["Chicago"]}]).json()["watermark"]
    assert "Markets = Chicago" in w


# ── THE AUDIT IS BEST-EFFORT; THE WATERMARK IS NOT ────────────────────────────────────────────────
def test_the_file_is_still_stamped_when_the_audit_insert_fails(api_client, wired, monkeypatch):
    # Before mig 1164 lands, inserting `scope` raises. §POS-01: the feature DEGRADES — the reader
    # still gets a correct account of the file, only the register row is missing.
    class _Boom:
        def schema(self, *_a, **_k):
            raise RuntimeError("column \"scope\" of relation \"export_event\" does not exist")
    monkeypatch.setattr("app.modules.core.router.get_supabase_admin", lambda: _Boom(),
                        raising=False)
    out = _post(api_client, "Bearer tok-a", scope=MARKETS_RUN)
    assert out.status_code == 200
    assert "Filters: Markets = NYC, NJ, LI" in out.json()["watermark"]
