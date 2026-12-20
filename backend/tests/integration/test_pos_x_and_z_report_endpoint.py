"""Integration: the X report, the Z report, and the closing that reads this platform's own register
(index §POS-27).

OWNER ASK 2026-12-19, verbatim: *"the end of the day closing at this time is not important for boost
or ttoal as this is the secondary system but for any other tenant who is unning as the promary pos
the closing report should be reconsiled with the pos sales and a proper x report and a z report be
generated with tender couns etc as a regular pos system does"*.

Real routing, the real router bodies, the real one homes — over the in-memory database double, with
conftest blocking every outbound socket. There is no staging Supabase (docs/TESTING.md).

WHAT THESE COVER THAT THE UNIT TESTS CANNOT. `tests/unit/test_pos_register_report.py` hands the pure
module a vocabulary and rows directly. It cannot see whether the ENDPOINTS reach for the org's own
vocabulary, whether an X writes nothing, or whether the FOURTH tender basis is actually read by the
one resolver every closing recon goes through — which is the defect: three declared bases and all
three a file somebody uploads.

MULTI-TENANT (project rule, 2026-10-30). Every case runs for THREE orgs with different declarations:
one that declared nothing, one with card processing suspended, and one that sells on no account.
"""
import pytest

from app.modules.pos import register_count as rc
from app.modules.pos import tender_vocabulary as tv

HOUSE = "00000000-0000-0000-0000-000000000001"     # declares nothing — the house vocabulary
EXTERNAL = "11111111-2222-3333-4444-555555555555"  # card processing suspended, terms off
NOTERMS = "99999999-8888-7777-6666-555555555555"   # terms off only
ORGS = (HOUSE, EXTERNAL, NOTERMS)

XRPT = "/api/v1/pos/register/x-report"
ZRPT = "/api/v1/pos/register/z-report"

STORE = {HOUSE: "B-1115", EXTERNAL: "L-01", NOTERMS: "V-01"}
#: A short, DISTINCT key per tenant — never derived from the uuid's last characters, which collided
#: for two orgs in §POS-23's fixture and double-counted one tenant's payments into another's sheet.
TAG = {HOUSE: "ho", EXTERNAL: "ex", NOTERMS: "nt"}
SESSION = {org: f"sess-{TAG[org]}" for org in ORGS}
OPENED = "2026-12-19T09:00:00+00:00"
FLOAT = 200.00
DAY = "2026-12-19"

SETTINGS = [
    {"org_id": EXTERNAL, "store_code": None, "key": tv.SUSPEND_CARDS_KEY, "value": True},
    {"org_id": EXTERNAL, "store_code": None, "key": tv.TERMS_ENABLED_KEY, "value": False},
    {"org_id": NOTERMS, "store_code": None, "key": tv.TERMS_ENABLED_KEY, "value": False},
]

#: One OPEN session per tenant, and one CLOSED one at the house store that recorded its tender count.
SESSIONS = [
    {"id": SESSION[org], "org_id": org, "store_code": STORE[org], "register_number": 1,
     "status": "open", "opened_by": "E240", "opened_at": OPENED, "opening_float": FLOAT,
     "opening_denominations": None, "closing_tenders": None, "closed_at": None, "counted": None}
    for org in ORGS
] + [
    {"id": "sess-closed", "org_id": HOUSE, "store_code": STORE[HOUSE], "register_number": 2,
     "status": "closed", "opened_by": "E240", "opened_at": OPENED, "opening_float": FLOAT,
     "opening_denominations": None, "closed_at": "2026-12-19T21:00:00+00:00", "counted": 350.00,
     "closing_tenders": {"cash": 350.00, "credit_card": 420.00, "check": 60.00, "terms": 250.00,
                         "debit_card": 0.0}},
    # A close from BEFORE migration 1172: no `closing_tenders` at all, only the drawer figure the
    # register has always stored. Its Z must show the cash leg counted and the rest UNCOUNTED.
    {"id": "sess-old", "org_id": HOUSE, "store_code": STORE[HOUSE], "register_number": 3,
     "status": "closed", "opened_by": "E240", "opened_at": OPENED,
     "closed_at": "2026-12-19T21:30:00+00:00", "opening_float": FLOAT, "counted": 355.50,
     "opening_denominations": None},
]

#: The same day at every tenant: cash, an integrated card sale, a check and a sale on account.
SALES = [{"id": f"sale-{TAG[org]}", "org_id": org, "store_code": STORE[org],
          "created_at": "2026-12-19T13:00:00+00:00", "status": "completed",
          "receipt_type": "sale", "subtotal": 800.00, "discount_total": 15.00,
          "tax_total": 85.50, "total": 885.50}
         for org in ORGS]
PAYMENTS = []
for _org in ORGS:
    PAYMENTS += [
        {"id": f"p1-{TAG[_org]}", "sale_id": f"sale-{TAG[_org]}", "payment_method": "cash",
         "amount": 155.50},
        {"id": f"p2-{TAG[_org]}", "sale_id": f"sale-{TAG[_org]}", "payment_method": "credit_card",
         "amount": 420.00},
        {"id": f"p3-{TAG[_org]}", "sale_id": f"sale-{TAG[_org]}", "payment_method": "check",
         "amount": 60.00},
        {"id": f"p4-{TAG[_org]}", "sale_id": f"sale-{TAG[_org]}", "payment_method": "terms",
         "amount": 250.00},
    ]
#: A voided sale at the house store — it took no money and must reach no leg and no count.
SALES.append({"id": "sale-void", "org_id": HOUSE, "store_code": STORE[HOUSE],
              "created_at": "2026-12-19T14:00:00+00:00", "status": "voided",
              "receipt_type": "sale", "subtotal": 999.00, "discount_total": 0.0,
              "tax_total": 0.0, "total": 999.00})
PAYMENTS.append({"id": "p-void", "sale_id": "sale-void", "payment_method": "cash", "amount": 999.00})


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    from app.modules.pos import router as pos_router
    monkeypatch.setattr("app.modules.pos.router.get_supabase", lambda: fake_supabase)
    app_module.dependency_overrides[pos_router._require_pos_access] = lambda: None
    monkeypatch.setattr("app.modules.pos.router._caller_ctx",
                        lambda *a, **k: {"super_admin": True, "perms": {}, "role": "admin"})
    monkeypatch.setattr("app.modules.pos.router._caller_employee", lambda *a, **k: "E240")
    monkeypatch.setattr("app.modules.pos.router._caller_store_keyset", lambda *a, **k: None)
    fake_supabase.seed("pos.register_sessions", SESSIONS)
    fake_supabase.seed("pos.sales", SALES)
    fake_supabase.seed("pos.sale_payments", PAYMENTS)
    fake_supabase.seed("pos.pos_settings", SETTINGS)
    yield fake_supabase
    app_module.dependency_overrides.clear()


def ask(api_client, url, org, session=None):
    r = api_client.get(url, params={"org_id": org, "session_id": session or SESSION[org]})
    assert r.status_code == 200, r.text
    return r.json()


def rows(body):
    return {r["key"]: r for r in body["tenders"]["rows"]}


# ── the routes exist where they are documented ───────────────────────────────────────────────────
def test_both_routes_are_registered(app_module):
    from app.core.path_redact import route_templates
    live = set(route_templates(app_module))
    assert XRPT in live and ZRPT in live


# ── §A. the X report ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", ORGS)
def test_A1_the_x_report_is_built_from_each_tenants_own_declared_tenders(wired, api_client, org):
    """The 2026-10-30 rule: each tenant's own vocabulary, never the house's."""
    body = ask(api_client, XRPT, org)
    assert [r["key"] for r in body["tenders"]["rows"]] == [t["key"] for t in tv.offered(
        {tv.SUSPEND_CARDS_KEY: org == EXTERNAL,
         tv.TERMS_ENABLED_KEY: org == HOUSE})]


@pytest.mark.parametrize("org", ORGS)
def test_A2_the_x_report_counts_nothing(wired, api_client, org):
    body = ask(api_client, XRPT, org)
    assert body["kind"] == "X" and body["final"] is False
    assert all(r["counted"] is None and r["variance"] is None for r in body["tenders"]["rows"])


@pytest.mark.parametrize("org", ORGS)
def test_A3_every_expected_figure_comes_from_the_server(wired, api_client, org):
    """A browser may say what it counted; it may never say what the drawer should hold."""
    body = ask(api_client, XRPT, org)
    assert rows(body)["cash"]["expected"] == round(FLOAT + 155.50, 2)
    assert body["drawer_expected"] == round(FLOAT + 155.50, 2)


@pytest.mark.parametrize("org", ORGS)
def test_A4_the_x_report_carries_the_day_beside_the_drawer(wired, api_client, org):
    body = ask(api_client, XRPT, org)
    assert body["sales"]["sales"] == 1
    assert body["sales"]["gross"] == 885.50
    assert body["sales"]["tax"] == 85.50
    assert body["sales"]["net"] == 800.00


def test_A5_a_voided_sale_reaches_no_leg_and_no_figure(wired, api_client):
    body = ask(api_client, XRPT, HOUSE)
    assert rows(body)["cash"]["expected"] == round(FLOAT + 155.50, 2)   # not + 999
    assert body["sales"]["gross"] == 885.50
    assert body["sales"]["voids"] == 0          # the read drops them, so none is reported here


@pytest.mark.parametrize("org", ORGS)
def test_A6_the_x_report_writes_nothing(wired, api_client, org):
    before = [dict(r) for r in wired.rows("pos.register_sessions")]
    ask(api_client, XRPT, org)
    assert [dict(r) for r in wired.rows("pos.register_sessions")] == before


# ── §B. the Z report ─────────────────────────────────────────────────────────────────────────────
def test_B1_the_z_report_is_final_and_carries_the_recorded_count(wired, api_client):
    body = ask(api_client, ZRPT, HOUSE, "sess-closed")
    assert body["kind"] == "Z" and body["final"] is True
    assert body["closed"] is True and body["tenders_recorded"] is True
    assert rows(body)["cash"]["counted"] == 350.00
    assert rows(body)["cash"]["variance"] == round(350.00 - (FLOAT + 155.50), 2)


def test_B2_a_close_from_before_the_migration_shows_the_drawer_counted_and_the_rest_uncounted(
        wired, api_client):
    """★ NOT COUNTED IS NOT ZERO. A Z on an older close must not claim every other leg balanced."""
    body = ask(api_client, ZRPT, HOUSE, "sess-old")
    assert body["tenders_recorded"] is False
    r = rows(body)
    assert r["cash"]["counted"] == 355.50
    assert r["credit_card"]["counted"] is None and r["credit_card"]["variance"] is None
    assert body["tenders"]["counted_all"] is False


def test_B3_a_z_on_an_open_register_says_so_rather_than_refusing(wired, api_client):
    """A manager may print the shape of the close before pressing it; the Z does not close anything."""
    body = ask(api_client, ZRPT, HOUSE)
    assert body["closed"] is False


@pytest.mark.parametrize("org", ORGS)
def test_B4_the_z_report_writes_nothing(wired, api_client, org):
    before = [dict(r) for r in wired.rows("pos.register_sessions")]
    ask(api_client, ZRPT, org)
    assert [dict(r) for r in wired.rows("pos.register_sessions")] == before


def test_B5_the_over_short_is_the_sheets_own_variance_and_is_not_recomputed(wired, api_client):
    body = ask(api_client, ZRPT, HOUSE, "sess-closed")
    assert body["variance_total"] == body["tenders"]["variance_total"]
    assert body["over_short"] in ("balanced", "over", "short")


# ── §C. the store bound (§POS-21) ────────────────────────────────────────────────────────────────
def test_C1_a_caller_outside_the_sessions_store_is_refused(wired, api_client, monkeypatch):
    monkeypatch.setattr("app.modules.pos.router._caller_store_keyset", lambda *a, **k: {"Z-99"})
    for url in (XRPT, ZRPT):
        r = api_client.get(url, params={"org_id": HOUSE, "session_id": SESSION[HOUSE]})
        assert r.status_code == 403, (url, r.text)


def test_C2_a_session_of_another_tenant_is_not_readable(wired, api_client):
    r = api_client.get(XRPT, params={"org_id": HOUSE, "session_id": SESSION[EXTERNAL]})
    assert r.status_code == 404, r.text


def test_C3_an_id_no_column_can_hold_answers_like_any_unknown_id(wired, api_client):
    """§CORE-71 — never a masked 500 that tells a caller its input was special."""
    for bad in ("123", "' or 1=1--"):
        r = api_client.get(XRPT, params={"org_id": HOUSE, "session_id": bad})
        assert r.status_code == 404, (bad, r.text)


# ── §D. the FOURTH tender basis ──────────────────────────────────────────────────────────────────
def test_D1_pos_is_a_declared_basis():
    from app.modules.closing import router as cr
    assert "pos" in cr.TENDER_BASES
    assert cr.TENDER_BASIS_LABEL["pos"]


def test_D2_the_house_default_did_not_move():
    """A tenant that has declared nothing reads exactly what it read yesterday."""
    from app.modules.closing import router as cr
    assert cr.TENDER_BASIS_DEFAULT == "x_report"
    assert cr.tender_basis_from_row(None)["basis"] == "x_report"
    assert cr.tender_basis_from_row({})["basis"] == "x_report"


def test_D3_the_pos_basis_has_no_upload_behind_it():
    """There is no file to send — which is the whole point of it. A reader must not be sent to an
    upload screen for a basis that reads the till."""
    from app.modules.closing import router as cr
    assert cr.TENDER_BASIS_UPLOAD_KIND.get("pos") is None
    for basis in ("x_report", "invoice", "x_report_else_invoice"):
        assert cr.TENDER_BASIS_UPLOAD_KIND[basis]


def test_D4_the_one_resolver_reads_the_register_when_the_basis_is_pos(wired, monkeypatch):
    from app.modules.closing import router as cr
    monkeypatch.setattr("app.modules.closing.router._xreport_rows_by_store",
                        lambda *a, **k: pytest.fail("the pos basis must not fetch the X-report leg"))
    monkeypatch.setattr("app.modules.closing.router._invoice_tenders_by_store",
                        lambda *a, **k: pytest.fail("the pos basis must not fetch the invoice leg"))
    monkeypatch.setattr("app.modules.pos.router._register_offered",
                        lambda client, org, store: tv.offered({}))
    out = cr._tender_split_by_store(wired, HOUSE, DAY, basis="pos")
    assert out["basis"] == "pos"
    assert out["basis_by_store"] == {STORE[HOUSE]: "pos"}
    assert out["totals"][STORE[HOUSE]]["cash"] == 155.50
    assert out["totals"][STORE[HOUSE]]["card"] == 420.00


def test_D5_a_day_the_till_rang_nothing_is_an_absent_store_not_a_zero(wired, monkeypatch):
    """The same honest gap the X-report leg answers with when no file has been imported."""
    from app.modules.closing import router as cr
    monkeypatch.setattr("app.modules.pos.router._register_offered",
                        lambda client, org, store: tv.offered({}))
    out = cr._tender_split_by_store(wired, HOUSE, "2026-12-18", basis="pos")
    assert out["totals"] == {}


def test_D6_one_tenants_register_never_reaches_another_tenants_split(wired, monkeypatch):
    from app.modules.closing import router as cr
    monkeypatch.setattr("app.modules.pos.router._register_offered",
                        lambda client, org, store: tv.offered({}))
    for org in ORGS:
        out = cr._tender_split_by_store(wired, org, DAY, basis="pos")
        assert set(out["totals"]) == {STORE[org]}, (org, out["totals"])


def test_D7_an_unplaced_tender_is_named_and_never_folded_into_another_gate(wired, monkeypatch):
    """★ MEASURED 2026-12-19: the register has offered a Check button since §POS-15 and the house
    tender ladder places it in NO canonical class. A customer's check must be REPORTED, not booked
    into `other` on the authority of nobody."""
    from app.modules.closing import router as cr
    monkeypatch.setattr("app.modules.pos.router._register_offered",
                        lambda client, org, store: tv.offered({}))
    agg = cr._tender_split_by_store(wired, HOUSE, DAY, basis="pos")["totals"][STORE[HOUSE]]
    assert agg["unclassed"] == 60.00 and "check" in agg["unclassed_keys"]
    assert agg["other"] == 250.00                    # the Store Account leg, which IS placed


def test_D8_a_basis_the_resolver_does_not_know_falls_back_to_the_house_default(wired):
    from app.modules.closing import router as cr
    out = cr._tender_split_by_store(wired, HOUSE, DAY, basis="not_a_basis")
    assert out["basis"] == cr.TENDER_BASIS_DEFAULT


def test_D9_a_register_leg_that_cannot_be_read_is_an_empty_answer_not_a_500(wired, monkeypatch):
    """★ NO LOCKOUT ★ — a closing page that cannot reach the till says it has no POS figure."""
    from app.modules.closing import router as cr
    monkeypatch.setattr("app.modules.pos.register_day.tenders_by_store",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert cr._pos_register_tenders_by_store(wired, HOUSE, DAY) == {}


def test_D10_setting_the_basis_without_the_migration_names_the_migration(wired, monkeypatch):
    """Degrading honestly: a 23514 means mig 1176 has not run, and the caller cannot guess that from
    a constraint name."""
    from app.modules.closing import router as cr

    class _Refuses:
        def schema(self, _s): return self
        def table(self, _t): return self
        def update(self, _v): return self
        def eq(self, *_a): return self
        def execute(self): raise RuntimeError('23514 violates check constraint')

    out = cr.put_tender_basis(_Refuses(), HOUSE, "pos")
    assert "1176" in out["error"]


def test_D11_the_drawer_key_is_still_a_vocabulary_fact(wired, api_client):
    """Unchanged by this section, and asserted so it cannot quietly become a key comparison."""
    assert rc.drawer_keys(tv.offered({})) == ["cash"]


# ── §E. the report surface (the house report rule) ───────────────────────────────────────────────
DAYRPT = "/api/v1/pos/register/day-reports"


def test_E1_the_report_route_is_registered(app_module):
    from app.core.path_redact import route_templates
    assert DAYRPT in set(route_templates(app_module))


def test_E2_the_report_lists_a_row_per_session_with_its_z_figures(wired, api_client):
    r = api_client.get(DAYRPT, params={"org_id": HOUSE})
    assert r.status_code == 200, r.text
    body = r.json()
    by_id = {s["session_id"]: s for s in body["sessions"]}
    assert set(by_id) == {SESSION[HOUSE], "sess-closed", "sess-old"}
    closed = by_id["sess-closed"]
    # Cash + card + check. The Store Account leg is NOT in the tally: `register_count.clean_counts`
    # narrows a count to the tenders that SETTLE NOW, and a sale on account is not something a till
    # counts. A figure typed against it is dropped rather than added, which is the right answer and
    # the reason this expectation is spelled out leg by leg.
    assert closed["counted_total"] == round(350.00 + 420.00 + 60.00, 2)
    assert closed["gross"] == 885.50 and closed["sales"] == 1


def test_E3_a_row_agrees_with_the_document_it_links_to(wired, api_client):
    """One figure, two surfaces — the list and the Z must not disagree."""
    row = next(s for s in api_client.get(DAYRPT, params={"org_id": HOUSE}).json()["sessions"]
               if s["session_id"] == "sess-closed")
    doc = ask(api_client, ZRPT, HOUSE, "sess-closed")
    assert row["variance_total"] == doc["variance_total"]
    assert row["drawer_expected"] == doc["drawer_expected"]
    assert row["over_short"] == doc["over_short"]


def test_E4_a_session_nothing_was_counted_on_shows_a_blank_and_not_a_zero(wired, api_client):
    """★ NOT COUNTED IS NOT ZERO — a reader must not be handed a 0.00 they could total."""
    row = next(s for s in api_client.get(DAYRPT, params={"org_id": HOUSE}).json()["sessions"]
               if s["session_id"] == SESSION[HOUSE])
    assert row["variance_total"] is None and row["over_short"] is None
    assert row["counted_all"] is False


def test_E5_the_report_is_bounded_by_the_callers_store_span(wired, api_client, monkeypatch):
    monkeypatch.setattr("app.modules.pos.router._caller_store_keyset", lambda *a, **k: {"Z-99"})
    body = api_client.get(DAYRPT, params={"org_id": HOUSE}).json()
    assert body["sessions"] == [] and body["count"] == 0


def test_E6_the_report_filters_by_store_and_by_date(wired, api_client):
    one = api_client.get(DAYRPT, params={"org_id": HOUSE, "store_code": STORE[HOUSE]}).json()
    assert {s["store_code"] for s in one["sessions"]} == {STORE[HOUSE]}
    none = api_client.get(DAYRPT, params={"org_id": HOUSE, "date_from": "2026-12-20"}).json()
    assert none["sessions"] == []


@pytest.mark.parametrize("org", ORGS)
def test_E7_one_tenants_sessions_never_appear_in_anothers_report(wired, api_client, org):
    body = api_client.get(DAYRPT, params={"org_id": org}).json()
    assert {s["store_code"] for s in body["sessions"]} == {STORE[org]}


def test_E8_the_report_writes_nothing(wired, api_client):
    before = [dict(r) for r in wired.rows("pos.register_sessions")]
    api_client.get(DAYRPT, params={"org_id": HOUSE})
    assert [dict(r) for r in wired.rows("pos.register_sessions")] == before
