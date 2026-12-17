"""Integration: THE KPI MTD EMAIL IMPORT IS ONE CARRIER'S DOOR — through the REAL app, every tenant.

OWNER (2026-12-17), looking at the KPI metrics page on his Boost estate: *"it shoudl not say import
paramount email in cellfonz ru s, paramaount is total not boost under the kpi metrics"*.

The panel was rendered unconditionally and the route took anybody's paste, so a tenant on one carrier
was invited to import another carrier's report — and, had anyone pasted one, its door TSPs would have
landed as that tenant's own KPI values.

WHAT THIS PINS, against a real request cycle:
  · the tenant whose declared carrier the feed applies to may import it;
  · every other tenant is REFUSED BY THE SERVER, not merely un-offered by the page (the frontend is
    never the gate: security checklist item 3);
  · a refusal carries the registry's own reason, and writes NOTHING;
  · a tenant that declared no carrier is refused rather than guessed;
  · the registry payload the page reads hides the kind for the same tenants the route refuses — one
    answer, two surfaces, so a door can never be drawn that the server will not open;
  · an anonymous caller cannot reach the route at all.

FOUR TENANTS, the live shapes of 2026-12-17: carrier 'boost' (the house estate), 'total', 'verizon',
and a franchise business whose carrier is its franchisor.
"""
import pytest

from app.modules.commcalc import report_kinds as RK

ORG_BOOST = "11111111-1111-1111-1111-111111111111"
ORG_TOTAL = "22222222-2222-2222-2222-222222222222"
ORG_VZ = "33333333-3333-3333-3333-333333333333"
ORG_UPS = "44444444-4444-4444-4444-444444444444"
HOUSE = RK.HOUSE_ORG
PATH = "/api/v1/commcalc/kpi-import/paramount"
KINDS_PATH = "/api/v1/commcalc/report-kinds"
PERIOD = "December 2026"

# The kind under test plus one unscoped neighbour, in the registry's own shape.
KINDS = [
    {"key": "ma_kpi_mtd_email", "label": "Master-agent MTD store performance report (email body)",
     "landing": "module", "applies_to_carrier": ["total"], "sort_order": 410,
     "what_in_it": "Per-door month-to-date performance figures, pasted from the email body."},
    {"key": "something_else", "label": "Something else", "landing": "other", "sort_order": 110},
]

# A report in the shape the parser takes: one table, first column Door TSP.
HTML = """
<table>
  <tr><th>Door TSP</th><th>Current Zulu%</th><th>Finalized 3MR%</th><th>Current TWP ALL%</th></tr>
  <tr><td>168872</td><td>50.0%</td><td>71.0%</td><td>67.0%</td></tr>
</table>
"""

#: Each tenant's own verified admin uid, so a mix-up shows as the wrong uid and not only a wrong count.
ADMIN = {org: "1111111%d-1111-4111-8111-111111111111" % i
         for i, org in enumerate((ORG_BOOST, ORG_TOTAL, ORG_VZ, ORG_UPS), start=1)}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """The real app, real middleware and real handler over the database double. Only the Supabase
    TOKEN VERIFICATION is replaced — no test may perform one — and the production posture
    (MULTI_TENANT_ENFORCE=1, live since 2026-07-04) is the one under test, because it is the posture
    that derives the acting tenant from the JWT."""
    monkeypatch.setenv("MULTI_TENANT_ENFORCE", "1")
    for dotted in ("app.modules.core.router.get_supabase", "app.modules.commcalc.router.get_supabase",
                   "app.modules.commcalc.router.sb", "app.modules.core.router.sb",
                   "app.core.actors.get_supabase"):
        monkeypatch.setattr(dotted, lambda: fake_supabase, raising=False)

    fake_supabase.seed("storeops.tenants", [
        {"org_id": ORG_BOOST, "name": "Alpha", "is_active": True, "vertical": None},
        {"org_id": ORG_TOTAL, "name": "Beta", "is_active": True, "vertical": None},
        {"org_id": ORG_VZ, "name": "Gamma", "is_active": True, "vertical": None},
        {"org_id": ORG_UPS, "name": "Delta", "is_active": True, "vertical": "ups_store"}])
    fake_supabase.seed("commcalc.carrier", [
        {"id": "c1", "org_id": ORG_BOOST, "name": "Carrier A", "code": "boost", "is_default": True},
        {"id": "c2", "org_id": ORG_TOTAL, "name": "Carrier B", "code": "total", "is_default": True},
        {"id": "c3", "org_id": ORG_VZ, "name": "Carrier C", "code": "verizon", "is_default": True},
        {"id": "c4", "org_id": ORG_UPS, "name": "Carrier D", "code": "upsstore", "is_default": True}])
    fake_supabase.seed("commcalc.pos_profile", [
        {"id": "p%d" % i, "org_id": o, "pos_key": "b2bsoft", "label": "POS", "is_active": True}
        for i, o in enumerate((ORG_BOOST, ORG_TOTAL, ORG_VZ, ORG_UPS))])
    fake_supabase.seed("commcalc.report_kind",
                       [{**RK.normalise_row({**k, "org_id": HOUSE}), "org_id": HOUSE} for k in KINDS])
    fake_supabase.seed("commcalc.ui_label_override", [])
    fake_supabase.seed("commcalc.kpi_actual", [])
    return fake_supabase


def _as(monkeypatch, org):
    """Make the next request a verified admin of `org` — the middleware's own resolution, stubbed at
    the one point a test cannot perform."""
    monkeypatch.setattr(
        "app.core.tenant_middleware._resolve_identity",
        lambda token: (True, False, (org,), org, {org: {"role": "admin", "twofa_enabled": False}},
                       ADMIN[org]))


def _post(api_client, monkeypatch, org, **body):
    _as(monkeypatch, org)
    return api_client.post(PATH, params={"org_id": org}, json={"period": PERIOD, "html": HTML, **body},
                           headers={"Authorization": "Bearer test-token"})


def _saved(db):
    return list(db.rows("commcalc.kpi_actual"))


# ── authority ─────────────────────────────────────────────────────────────────────────────────────
def test_an_anonymous_caller_cannot_import_anything(api_client, wired, monkeypatch):
    assert api_client.post(PATH, json={"period": PERIOD, "html": HTML}).status_code in (401, 403)
    assert _saved(wired) == []


# ── the carrier whose report it is ────────────────────────────────────────────────────────────────
def test_the_tenant_on_the_feeds_carrier_may_preview_and_import_it(api_client, wired, monkeypatch):
    r = _post(api_client, monkeypatch, ORG_TOTAL, dry_run=True)
    assert r.status_code == 200, r.text
    assert r.json()["stores"] == 1 and r.json()["values"] >= 3, r.json()

    r = _post(api_client, monkeypatch, ORG_TOTAL)
    assert r.status_code == 200, r.text
    assert r.json()["saved"] >= 3, r.json()
    assert {row["org_id"] for row in _saved(wired)} == {ORG_TOTAL}


# ── every other tenant ────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", [ORG_BOOST, ORG_VZ, ORG_UPS])
def test_a_tenant_on_another_carrier_is_refused_by_the_server(api_client, wired, monkeypatch, org):
    r = _post(api_client, monkeypatch, org)
    assert r.status_code == 403, r.text
    assert "not offered" in r.text.lower(), r.text
    assert _saved(wired) == [], "a refused import must write nothing"


@pytest.mark.parametrize("org", [ORG_BOOST, ORG_VZ, ORG_UPS])
def test_a_refusal_says_which_carrier_the_report_belongs_to(api_client, wired, monkeypatch, org):
    assert "total" in _post(api_client, monkeypatch, org).json()["detail"].lower()


def test_a_dry_run_is_refused_for_another_carrier_too(api_client, wired, monkeypatch):
    """A preview reads a report that is not this tenant's — the gate is the door, not the write."""
    assert _post(api_client, monkeypatch, ORG_BOOST, dry_run=True).status_code == 403


def test_a_tenant_that_declared_no_carrier_is_refused(api_client, wired, monkeypatch):
    wired.seed("commcalc.carrier", [c for c in wired.rows("commcalc.carrier") if c["org_id"] != ORG_TOTAL])
    assert _post(api_client, monkeypatch, ORG_TOTAL).status_code == 403


# ── the page and the route read ONE answer ────────────────────────────────────────────────────────
def _offered_to_the_page(client, monkeypatch, org):
    _as(monkeypatch, org)
    r = client.get(KINDS_PATH, params={"org_id": org}, headers={"Authorization": "Bearer test-token"})
    assert r.status_code == 200, r.text
    return "ma_kpi_mtd_email" in {k["key"] for k in r.json()["kinds"]}


def test_the_page_is_told_exactly_what_the_route_will_open(api_client, wired, monkeypatch):
    assert _offered_to_the_page(api_client, monkeypatch, ORG_TOTAL) is True
    for org in (ORG_BOOST, ORG_VZ, ORG_UPS):
        assert _offered_to_the_page(api_client, monkeypatch, org) is False, org
        assert _post(api_client, monkeypatch, org).status_code == 403, org


def test_the_withheld_kind_comes_back_with_its_reason_so_the_page_can_say_why(api_client, wired, monkeypatch):
    _as(monkeypatch, ORG_BOOST)
    r = api_client.get(KINDS_PATH, params={"org_id": ORG_BOOST},
                       headers={"Authorization": "Bearer test-token"})
    hidden = {h["key"]: h["why"] for h in r.json()["hidden"]}
    assert "ma_kpi_mtd_email" in hidden, hidden
    assert "total" in hidden["ma_kpi_mtd_email"], hidden
