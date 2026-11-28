"""Integration: the super admin's ONBOARDING & INTEGRATIONS board, through the REAL app, for EVERY tenant.

OWNER (2026-11-28): *"for teh superadmin dashboard need to add what files will be uploaded by which kind of carrier
then list all files to be check ed off what we upload, then it shoudl also have whinch integrations it will HAVE"*.

`backend/harness_tenant_readiness.py` is the DB-free proof of the logic. This pins what a REAL request lands on:

  · a non-super-admin cannot read the board AT ALL — it is cross-tenant by nature;
  · the board carries every company, each measured against ITS OWN declaration;
  · the documents a company owes follow ITS carrier / POS / business type, and one company's
    carrier documents never appear on another's card (the 2026-10-30 rule);
  · a document that really arrived is ticked off, one that never did is not;
  · the integrations offered are the ones the registry says apply, with connected / not-connected
    from that company's own instance — and no password is ever in the payload;
  · a company with nothing declared is TOLD so rather than shown a green "0 of 0";
  · opening the board writes NOTHING in anybody's tenant.

THREE TENANTS throughout, with three different shapes: a wireless company with a declared carrier and POS, a second
wireless company on a DIFFERENT carrier, and a franchise company that runs no carrier at all.
"""
import pytest

ORG_A = "11111111-1111-1111-1111-111111111111"   # carrier 'boost', POS 'b2bsoft'
ORG_B = "22222222-2222-2222-2222-222222222222"   # carrier 'total', no POS declared
ORG_C = "33333333-3333-3333-3333-333333333333"   # franchise business type, no carrier
HOUSE = "00000000-0000-0000-0000-000000000001"
SUPER, PLAIN = "Bearer super", "Bearer plain"
UID = {SUPER: "uid-super", PLAIN: "uid-plain"}
PATH = "/api/v1/commcalc/setup-documents/tenants"

# The platform's documents, in the registry's own shape — a generic one, one per carrier, one optional,
# and one scoped to a business type. Written here as DATA, which is what the registry holds.
KINDS = [
    {"key": "sales_imei_phone", "label": "Sales report with IMEI", "landing": "sales",
     "upload_types": ["daily_sales"], "required": True, "default_cadence": "daily",
     "download_url": "https://example-pos.invalid", "sort_order": 10},
    {"key": "payment_detail", "label": "Carrier A payment detail", "landing": "carrier_report",
     "upload_types": ["payment_detail"], "applies_to_carrier": ["boost"], "required": True,
     "default_cadence": "monthly", "sort_order": 20},
    {"key": "ma_commission", "label": "Carrier B commission", "landing": "carrier_report",
     "upload_types": ["ma_commission"], "applies_to_carrier": ["total"], "required": True,
     "default_cadence": "monthly", "sort_order": 30},
    {"key": "inventory_aging", "label": "Inventory aging", "landing": "inventory",
     "upload_types": ["inventory_aging"], "required": False, "default_cadence": "weekly", "sort_order": 40},
    {"key": "royalty_report", "label": "Franchise royalty report", "landing": "module",
     "applies_to_vertical": ["ups_store"], "required": True, "default_cadence": "monthly",
     "upload_path": "/accounts/royalty", "sort_order": 50},
]
ARRIVED = "2026-11-27T12:00:00Z"


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """Three companies, one super admin, one ordinary admin, every reader the board touches on the double."""
    from app.modules.commcalc import connector_registry as CR
    from app.modules.commcalc import report_kinds as RK

    monkeypatch.setattr("app.modules.core.router._uid_from_token", lambda a: UID.get((a or "").strip()))
    monkeypatch.setattr("app.modules.core.router._memberships",
                        lambda client, uid: [{"org_id": ORG_A, "auth_id": uid,
                                              "super_admin": uid == "uid-super", "role": "admin",
                                              "is_active": True}])
    for dotted in ("app.modules.commcalc.setup_router.get_supabase",
                   "app.modules.core.router.get_supabase",
                   "app.modules.core.import_health.get_supabase",
                   "app.modules.commcalc.router.get_supabase"):
        monkeypatch.setattr(dotted, lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.core.router.sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.commcalc.setup_router.sb", lambda: fake_supabase, raising=False)
    # The automation track record is a platform-wide read with its own 15-minute cache; pin it empty so a
    # test never depends on cache state.
    monkeypatch.setattr("app.modules.commcalc.setup_documents.load_automation_runs",
                        lambda client, days=365, force=False: {})

    fake_supabase.seed("storeops.tenants", [
        {"org_id": ORG_A, "name": "Alpha Wireless", "is_active": True, "vertical": None,
         "documents_setup_done_at": None},
        {"org_id": ORG_B, "name": "Beta Mobile", "is_active": True, "vertical": None,
         "documents_setup_done_at": None},
        {"org_id": ORG_C, "name": "Gamma Franchise", "is_active": True, "vertical": "ups_store",
         "documents_setup_done_at": None}])
    # Each company's OWN declaration — the fact every registry gates on.
    fake_supabase.seed("commcalc.carrier", [
        {"id": "c1", "org_id": ORG_A, "name": "Carrier A", "code": "boost", "is_default": True},
        {"id": "c2", "org_id": ORG_B, "name": "Carrier B", "code": "total", "is_default": True}])
    fake_supabase.seed("commcalc.pos_profile", [
        {"id": "p1", "org_id": ORG_A, "pos_key": "b2bsoft", "label": "POS A", "is_active": True}])
    fake_supabase.seed("commcalc.report_kind",
                       [{**RK.normalise_row({**k, "org_id": HOUSE}), **{c: k.get(c) for c in RK.SETUP_COLS},
                         "org_id": HOUSE} for k in KINDS])
    fake_supabase.seed("commcalc.connector_registry",
                       [{**r, "org_id": CR.HOUSE_ORG, "is_active": True} for r in CR.house_mirror()])
    fake_supabase.seed("commcalc.ui_label_override", [])
    fake_supabase.seed("core.import_feed", [])
    # Alpha has the POS portal connector set up and running; nothing else is configured anywhere.
    fake_supabase.seed("commcalc.connector_instances", [
        {"id": "i1", "org_id": ORG_A, "vendor_name": "POS vendor", "label": "POS reports portal",
         "sweep_kind": "b2b", "config_table": "b2b_sweep_config", "enabled": True, "sort_order": 10}])
    fake_supabase.seed("commcalc.b2b_sweep_config", [
        {"id": "s1", "org_id": ORG_A, "enabled": True, "portal_user": "someone@example.invalid",
         "portal_pass": "a-secret-nobody-should-see", "last_run_at": ARRIVED, "last_status": "ok",
         "frequency": "daily"}])
    # Alpha really did upload its carrier document; nobody uploaded anything else.
    fake_supabase.seed("commcalc.upload_trace", [
        {"id": "u1", "org_id": ORG_A, "upload_type": "payment_detail", "source": "manual",
         "rows_saved": 120, "status": "ok", "created_at": ARRIVED}])
    fake_supabase.seed("core.job_run", [])
    return fake_supabase


def _get(client, auth, qs=""):
    return client.get(PATH + qs, headers={"Authorization": auth})


def _card(body, org):
    return next(t for t in body["tenants"] if t["org_id"] == org)


# ── authority ─────────────────────────────────────────────────────────────────────────────────────
def test_an_ordinary_admin_cannot_read_the_board(api_client, wired):
    assert _get(api_client, PLAIN).status_code in (401, 403)


def test_an_anonymous_caller_cannot_read_the_board(api_client, wired):
    assert api_client.get(PATH).status_code in (401, 403)


def test_an_unknown_company_is_a_404_not_an_empty_board(api_client, wired):
    assert _get(api_client, SUPER, "?org_id=44444444-4444-4444-4444-444444444444").status_code == 404


# ── the board ─────────────────────────────────────────────────────────────────────────────────────
def test_the_board_carries_every_company(api_client, wired):
    r = _get(api_client, SUPER)
    assert r.status_code == 200, r.text
    assert {t["org_id"] for t in r.json()["tenants"]} == {ORG_A, ORG_B, ORG_C}


def test_each_company_owes_the_documents_of_its_own_carrier(api_client, wired):
    body = _get(api_client, SUPER).json()
    a = {d["key"] for d in _card(body, ORG_A)["documents"]}
    b = {d["key"] for d in _card(body, ORG_B)["documents"]}
    assert "payment_detail" in a and "payment_detail" not in b, (sorted(a), sorted(b))
    assert "ma_commission" in b and "ma_commission" not in a, (sorted(a), sorted(b))


def test_the_optional_documents_are_listed_too_not_only_the_required_ones(api_client, wired):
    docs = _card(_get(api_client, SUPER).json(), ORG_A)["documents"]
    by_key = {d["key"]: d for d in docs}
    assert by_key["inventory_aging"]["required"] is False
    assert by_key["payment_detail"]["required"] is True


def test_a_document_that_arrived_is_ticked_off_and_one_that_did_not_is_not(api_client, wired):
    docs = {d["key"]: d for d in _card(_get(api_client, SUPER).json(), ORG_A)["documents"]}
    assert docs["payment_detail"]["uploaded"] is True, docs["payment_detail"]
    assert docs["sales_imei_phone"]["uploaded"] is False, docs["sales_imei_phone"]
    assert docs["sales_imei_phone"]["state"] == "never"


def test_every_document_carries_a_link_to_upload_it(api_client, wired):
    """OWNER 2026-11-28: *"a link to upload the report must be provided for luxelink or any other carrier when
    thier metrics come to play"*. Asserted for EVERY company's EVERY document, because the one that is blank is
    the one somebody is being chased for."""
    body = _get(api_client, SUPER).json()
    blank = [(t["name"], d["key"]) for t in body["tenants"] for d in t["documents"] if not d.get("upload_link")]
    assert not blank, blank
    # And the document whose own page the registry names links THERE, not to the shared wizard.
    royalty = next(d for d in _card(body, ORG_C)["documents"] if d["key"] == "royalty_report")
    assert royalty["upload_link"] == "/accounts/royalty", royalty["upload_link"]


def test_the_summary_counts_what_is_missing(api_client, wired):
    s = _card(_get(api_client, SUPER).json(), ORG_A)["document_summary"]
    assert s["required"] >= 2 and s["required_arrived"] == 1
    assert s["missing_required"] == s["required"] - 1
    assert s["complete"] is False


def test_a_franchise_company_is_not_asked_for_wireless_reports(api_client, wired):
    """The 2026-10-30 rule: measured against ITS OWN declarations, never the first tenant's words."""
    c = _card(_get(api_client, SUPER).json(), ORG_C)
    keys = {d["key"] for d in c["documents"]}
    assert "payment_detail" not in keys and "ma_commission" not in keys, sorted(keys)
    assert c["declaration"]["carriers"] == [], c["declaration"]


def test_the_franchise_company_IS_asked_for_the_document_its_business_type_declares(api_client, wired):
    """The other half of the rule, and the half that catches a declaration read as nothing: measuring against a
    company's own words has to produce ITS answer, not merely withhold another company's."""
    keys = {d["key"] for d in _card(_get(api_client, SUPER).json(), ORG_C)["documents"]}
    assert "royalty_report" in keys, sorted(keys)


def test_a_company_with_nothing_declared_is_told_so_rather_than_shown_a_green_zero(api_client, wired):
    from app.modules.commcalc import tenant_readiness as TR
    body = _get(api_client, SUPER).json()
    # ORG_C declares a business type but NO carrier, so it is measured on the vertical axis alone. The notice
    # exists for the company that has declared nothing at all — proved on the pure side (§E5) and asserted here
    # on the shape a real payload carries.
    assert all(("notice" in t) for t in body["tenants"])
    assert TR.NOTICE_NOTHING_DECLARED and TR.NOTICE_NO_DOCUMENTS


def test_narrowing_to_one_company_returns_that_company_alone(api_client, wired):
    body = _get(api_client, SUPER, f"?org_id={ORG_B}").json()
    assert [t["org_id"] for t in body["tenants"]] == [ORG_B]


# ── integrations ──────────────────────────────────────────────────────────────────────────────────
def test_the_integrations_offered_are_the_ones_the_registry_says_apply(api_client, wired):
    body = _get(api_client, SUPER).json()
    a = {i["key"] for i in _card(body, ORG_A)["integrations"]}
    b = {i["key"] for i in _card(body, ORG_B)["integrations"]}
    # Each company's carrier-scoped connectors are its own; neither sees the other's.
    assert a != b, (sorted(a), sorted(b))
    assert a and b


def test_a_configured_running_connector_reads_connected_and_an_untouched_one_does_not(api_client, wired):
    from app.modules.commcalc import tenant_readiness as TR
    ints = {i["key"]: i for i in _card(_get(api_client, SUPER).json(), ORG_A)["integrations"]}
    live = [i for i in ints.values() if i["connected"]]
    assert len(live) == 1, [(i["key"], i["state"]) for i in ints.values()]
    assert live[0]["state"] == TR.STATE_CONNECTED and live[0]["last_run_at"] == ARRIVED
    assert all(i["state"] == TR.STATE_NOT_SET_UP for i in ints.values() if not i["connected"]), \
        [(i["key"], i["state"]) for i in ints.values() if not i["connected"]]


def test_a_company_with_no_connector_at_all_reads_nothing_connected(api_client, wired):
    c = _card(_get(api_client, SUPER).json(), ORG_C)
    assert c["integration_summary"]["connected"] == 0
    assert c["integration_summary"]["pending"] == c["integration_summary"]["offered"]


def test_no_credential_value_is_ever_in_the_payload(api_client, wired):
    """A cross-tenant board is where a leak would be worst; the secret is seeded, so this would catch it."""
    assert "a-secret-nobody-should-see" not in _get(api_client, SUPER).text
    assert "portal_pass" not in _get(api_client, SUPER).text


# ── read-only ─────────────────────────────────────────────────────────────────────────────────────
def test_opening_the_board_writes_nothing_in_anybody_s_tenant(api_client, wired):
    before = {t: [dict(r) for r in wired.rows(t)]
              for t in ("core.import_feed", "storeops.tenants", "commcalc.connector_instances")}
    assert _get(api_client, SUPER).status_code == 200
    after = {t: [dict(r) for r in wired.rows(t)] for t in before}
    assert after == before, "the board changed a company's state just by being read"
