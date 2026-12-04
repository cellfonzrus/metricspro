"""Integration: WHAT THIS TENANT UPLOADS, through the REAL app, for every tenant shape.

OWNER (2026-12-03): *"mention clearly what reports need to be uploaded so the user know what they have
to do … the onboarding link is a great tool to upload but onboarding means first time and the user will
forget what to do the next time, so it has to be built as Intuitive so the user knows what files to be
uploaded for which carrier, once the carrier is selected at the begins of setting the tent the other
uploads should be hidden automatically with an option to inside"*.

`backend/harness_upload_catalog.py` is the DB-free proof of the logic. This pins what a REAL request to
`GET /commcalc/setup-documents` lands on:

  · the catalog carries EVERY document this tenant uploads, not only the required ones — the defect:
    an optional document taken by the guided intake was listed by no surface at all;
  · every row says where it is uploaded, and the link is always a real page;
  · each tenant is measured against ITS OWN declaration, and one tenant's documents never appear in
    another's catalog (the 2026-10-30 multi-tenant rule);
  · a tenant whose business type runs no carrier is not asked for the general wireless reports — and
    is TOLD that is the reason, not "you declared no carrier";
  · what the declaration withheld comes back with a reason per row, not as a count;
  · listing a document does not schedule it: no reminder feed is registered for an optional one;
  · the required subset the setup gate is computed from is unchanged;
  · an anonymous caller cannot read any of it.

FOUR TENANTS: a company on carrier A with a POS, a company on carrier B with the same POS, a company on
carrier C with a different POS, and a company whose business type runs no carrier at all.
"""
import pytest

ORG_A = "11111111-1111-1111-1111-111111111111"   # carrier 'boost', POS 'b2bsoft'
ORG_B = "22222222-2222-2222-2222-222222222222"   # carrier 'total', POS 'b2bsoft'
ORG_C = "33333333-3333-3333-3333-333333333333"   # carrier 'verizon', POS 'rq'
ORG_D = "44444444-4444-4444-4444-444444444444"   # franchise business type — runs no carrier
HOUSE = "00000000-0000-0000-0000-000000000001"
PATH = "/api/v1/commcalc/setup-documents"
ARRIVED = "2026-12-01T12:00:00Z"

# The platform's documents in the registry's own shape, as DATA. Deliberately includes the three the
# owner named: one with an upload route, one captured as a custom sheet, and one with NO route at all
# (the by-invoice export, whose tender columns are declared at the guided intake).
KINDS = [
    {"key": "sales_imei_phone", "label": "Sales report with IMEI", "landing": "sales",
     "upload_types": ["daily_sales", "sales"], "required": True, "default_cadence": "daily", "sort_order": 10,
     "what_in_it": "Every sale line with the device serial."},
    {"key": "sales_by_invoice", "label": "Sales by invoice with tender types", "landing": "invoice",
     "upload_types": [], "required": False, "default_cadence": "monthly", "sort_order": 25,
     "what_in_it": "One row per invoice, one amount column per tender type."},
    {"key": "pos_sales_by_product", "label": "Sales by product", "landing": "custom_import",
     "upload_types": [], "custom_sheet_label": "Sales by Product", "applies_to_pos": ["b2bsoft"],
     "required": False, "default_cadence": "monthly", "sort_order": 30},
    {"key": "payment_detail", "label": "Carrier A payment detail", "landing": "carrier_report",
     "upload_types": ["payment_detail"], "applies_to_carrier": ["boost"], "required": True,
     "default_cadence": "monthly", "sort_order": 40},
    {"key": "ma_commission", "label": "Carrier B commission", "landing": "carrier_report",
     "upload_types": ["ma_commission"], "applies_to_carrier": ["total"], "required": True,
     "default_cadence": "monthly", "sort_order": 50},
    {"key": "vip_workbook", "label": "Distributor workbook", "landing": "module",
     "upload_types": ["vip_workbook"], "required": False, "default_cadence": "weekly", "sort_order": 60},
    {"key": "royalty_report", "label": "Franchise royalty report", "landing": "module",
     "applies_to_vertical": ["ups_store"], "required": True, "default_cadence": "monthly",
     "upload_path": "/accounts/royalty", "sort_order": 70},
]
AUTH = {ORG_A: "Bearer a", ORG_B: "Bearer b", ORG_C: "Bearer c", ORG_D: "Bearer d"}
UID = {v: "uid-" + k[0] for k, v in AUTH.items()}
ORG_OF = {v: k for k, v in AUTH.items()}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """Four companies, one admin each, every reader the endpoint touches on the double."""
    from app.modules.commcalc import report_kinds as RK

    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda a: UID.get((a or "").strip()))

    def _memberships(client, uid):
        org = next((o for o, tok in AUTH.items() if UID[tok] == uid), None)
        if not org:
            return []
        return [{"org_id": org, "auth_id": uid, "super_admin": False, "role": "admin", "is_active": True}]

    monkeypatch.setattr("app.modules.core.router._memberships", _memberships)
    for dotted in ("app.modules.commcalc.setup_router.get_supabase",
                   "app.modules.core.router.get_supabase",
                   "app.modules.core.import_health.get_supabase",
                   "app.modules.commcalc.router.get_supabase"):
        monkeypatch.setattr(dotted, lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.core.router.sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.commcalc.setup_router.sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.commcalc.setup_documents.load_automation_runs",
                        lambda client, days=365, force=False: {})

    fake_supabase.seed("storeops.tenants", [
        {"org_id": ORG_A, "name": "Alpha", "is_active": True, "vertical": None, "documents_setup_done_at": ARRIVED},
        {"org_id": ORG_B, "name": "Beta", "is_active": True, "vertical": None, "documents_setup_done_at": ARRIVED},
        {"org_id": ORG_C, "name": "Gamma", "is_active": True, "vertical": None, "documents_setup_done_at": ARRIVED},
        {"org_id": ORG_D, "name": "Delta", "is_active": True, "vertical": "ups_store",
         "documents_setup_done_at": ARRIVED}])
    fake_supabase.seed("commcalc.carrier", [
        {"id": "c1", "org_id": ORG_A, "name": "Carrier A", "code": "boost", "is_default": True},
        {"id": "c2", "org_id": ORG_B, "name": "Carrier B", "code": "total", "is_default": True},
        {"id": "c3", "org_id": ORG_C, "name": "Carrier C", "code": "verizon", "is_default": True}])
    fake_supabase.seed("commcalc.pos_profile", [
        {"id": "p1", "org_id": ORG_A, "pos_key": "b2bsoft", "label": "POS A", "is_active": True},
        {"id": "p2", "org_id": ORG_B, "pos_key": "b2bsoft", "label": "POS A", "is_active": True},
        {"id": "p3", "org_id": ORG_C, "pos_key": "rq", "label": "POS B", "is_active": True}])
    fake_supabase.seed("commcalc.report_kind",
                       [{**RK.normalise_row({**k, "org_id": HOUSE}), **{c: k.get(c) for c in RK.SETUP_COLS},
                         "org_id": HOUSE} for k in KINDS])
    fake_supabase.seed("commcalc.ui_label_override", [])
    fake_supabase.seed("core.import_feed", [])
    fake_supabase.seed("commcalc.upload_trace", [
        {"id": "u1", "org_id": ORG_A, "upload_type": "payment_detail", "source": "manual",
         "rows_saved": 120, "status": "ok", "created_at": ARRIVED}])
    fake_supabase.seed("core.job_run", [])
    return fake_supabase


def _get(client, org):
    return client.get(PATH, headers={"Authorization": AUTH[org]})


def _body(client, org):
    r = _get(client, org)
    assert r.status_code == 200, r.text
    return r.json()


def _cat(client, org):
    return {d["key"]: d for d in _body(client, org)["catalog"]}


# ── authority ─────────────────────────────────────────────────────────────────────────────────────
def test_an_anonymous_caller_cannot_read_what_a_company_uploads(api_client, wired):
    assert api_client.get(PATH).status_code in (401, 403)


# ── the catalog is wider than the gate's required subset ──────────────────────────────────────────
def test_the_catalog_carries_the_optional_documents_the_wizard_list_never_showed(api_client, wired):
    body = _body(api_client, ORG_A)
    cat, req = {d["key"] for d in body["catalog"]}, {d["key"] for d in body["documents"]}
    assert "sales_by_invoice" in cat, sorted(cat)
    assert "sales_by_invoice" not in req, sorted(req)
    assert req < cat, (sorted(req), sorted(cat))


def test_the_three_reports_the_owner_named_are_all_in_the_catalog(api_client, wired):
    cat = _cat(api_client, ORG_A)
    assert {"sales_by_invoice", "pos_sales_by_product", "vip_workbook"} <= set(cat), sorted(cat)


def test_a_document_with_no_upload_route_still_says_where_it_is_uploaded(api_client, wired):
    """The reported defect: it had no route, so the recurring Uploads page rendered nothing for it."""
    d = _cat(api_client, ORG_A)["sales_by_invoice"]
    assert not d["upload_types"]
    assert d["upload_link"] == "/onboarding/intake", d


def test_every_catalogued_document_has_a_route_or_a_link_inside_the_app(api_client, wired):
    for org in (ORG_A, ORG_B, ORG_C, ORG_D):
        for d in _body(api_client, org)["catalog"]:
            assert d["upload_types"] or d["upload_link"], (org, d["key"])
            assert (d["upload_link"] or "/").startswith("/"), (org, d["key"], d["upload_link"])


def test_a_document_with_its_own_page_links_to_that_page(api_client, wired):
    assert _cat(api_client, ORG_D)["royalty_report"]["upload_link"] == "/accounts/royalty"


def test_the_catalog_says_what_each_report_is_and_how_often_it_is_due(api_client, wired):
    d = _cat(api_client, ORG_A)["sales_by_invoice"]
    assert d["what_in_it"] and d["cadence"] in ("daily", "weekly", "monthly"), d


def test_a_document_that_arrived_is_ticked_off_and_one_that_did_not_is_not(api_client, wired):
    cat = _cat(api_client, ORG_A)
    assert cat["payment_detail"]["uploaded"] is True, cat["payment_detail"]
    assert cat["sales_by_invoice"]["uploaded"] is False


# ── every tenant, measured against its own declaration ────────────────────────────────────────────
def test_each_company_is_asked_for_its_own_carriers_documents_only(api_client, wired):
    a, b, c = _cat(api_client, ORG_A), _cat(api_client, ORG_B), _cat(api_client, ORG_C)
    assert "payment_detail" in a and "payment_detail" not in b and "payment_detail" not in c
    assert "ma_commission" in b and "ma_commission" not in a and "ma_commission" not in c


def test_a_pos_scoped_document_follows_the_pos_not_the_carrier(api_client, wired):
    assert "pos_sales_by_product" in _cat(api_client, ORG_A)
    assert "pos_sales_by_product" in _cat(api_client, ORG_B)
    assert "pos_sales_by_product" not in _cat(api_client, ORG_C)


def test_the_unscoped_documents_are_offered_to_every_carrier_company(api_client, wired):
    for org in (ORG_A, ORG_B, ORG_C):
        assert "sales_by_invoice" in _cat(api_client, org), org


def test_a_business_that_runs_no_carrier_is_not_asked_for_the_wireless_reports(api_client, wired):
    cat = _cat(api_client, ORG_D)
    assert "sales_imei_phone" not in cat and "sales_by_invoice" not in cat, sorted(cat)
    assert "royalty_report" in cat, sorted(cat)


# ── what was withheld, and why ────────────────────────────────────────────────────────────────────
def test_what_the_declaration_withheld_comes_back_with_a_reason_per_row(api_client, wired):
    w = _body(api_client, ORG_A)["withheld"]
    assert w and all(r.get("key") and r.get("why") for r in w), w
    assert "ma_commission" in {r["key"] for r in w}
    assert "payment_detail" not in {r["key"] for r in w}


def test_withheld_and_offered_never_overlap(api_client, wired):
    for org in (ORG_A, ORG_B, ORG_C, ORG_D):
        body = _body(api_client, org)
        assert not ({r["key"] for r in body["withheld"]} & {d["key"] for d in body["catalog"]}), org


def test_a_no_carrier_business_is_told_its_business_type_is_the_reason(api_client, wired):
    """Not 'you declared no carrier' — that sends somebody to fix a declaration that was never it."""
    why = " ".join(r["why"] for r in _body(api_client, ORG_D)["withheld"])
    assert "runs no carrier" in why, why


# ── listing is not scheduling, and the gate is unchanged ──────────────────────────────────────────
def test_listing_an_optional_document_does_not_start_reminding_anybody_about_it(api_client, wired):
    _body(api_client, ORG_A)
    feeds = {r["feed_key"] for r in wired.rows("core.import_feed") if str(r.get("org_id")) == ORG_A}
    assert "kind:sales_by_invoice" not in feeds, sorted(feeds)
    assert "kind:payment_detail" in feeds, sorted(feeds)


def test_the_gate_is_still_computed_from_the_required_subset(api_client, wired):
    body = _body(api_client, ORG_A)
    assert set(body["gate"]["pending"]) <= {d["key"] for d in body["documents"] if d["required"]}
    assert "sales_by_invoice" not in body["gate"]["pending"]


def test_the_payload_still_carries_what_its_older_callers_read(api_client, wired):
    body = _body(api_client, ORG_A)
    for k in ("company", "documents", "gate", "wizard_path", "uses_carriers"):
        assert k in body, k
