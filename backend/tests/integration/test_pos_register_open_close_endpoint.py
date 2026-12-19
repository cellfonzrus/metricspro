"""Integration: open the register on a declared cash float, close it on a counted tender sheet
(index §POS-22).

OWNER ASK 2026-12-19, verbatim: *"Open the POs for all sales rep in Cellfonz r us boost and create a
cash register open and close process for all stores with tender count at the end of the day and cash
declare at the beginning of the day"*.

Real routing, the real router bodies, the real one homes — over the in-memory database double, with
conftest blocking every outbound socket. There is no staging Supabase, so "integration" here means
the app, not a real database (docs/TESTING.md).

WHAT THESE COVER THAT THE UNIT TESTS CANNOT. `tests/unit/test_pos_register_count.py` hands
`register_count.sheet` a vocabulary and payment rows directly. It cannot see whether the ENDPOINTS
reach for them, which is the whole defect: the close KNEW how to compare one number and the sheet it
should have been comparing was never asked for. So these drive the real endpoints and assert

  * the sheet is built from the ORG's own declared tenders, resolved through `pos.pos_settings`;
  * every expected figure comes back from the SERVER — a browser may say what it counted and never
    what the drawer should hold;
  * the close hands the per-tender counts to the RPC and NEVER an expected figure;
  * a caller outside the session's store span is refused before anything is read (§POS-21);
  * `drawer-cash` and the close sheet agree, because they now dereference one home.

MULTI-TENANT (project rule, 2026-10-30). Every case runs for THREE orgs with different declarations:
one that declared nothing, one with integrated card processing suspended, and one that sells on no
account at all. A fixture where every tenant offers the same buttons cannot see a vocabulary leak.
"""
import pytest

from app.modules.pos import register_count as rc
from app.modules.pos import tender_vocabulary as tv

HOUSE = "00000000-0000-0000-0000-000000000001"     # declares nothing — the house vocabulary
EXTERNAL = "11111111-2222-3333-4444-555555555555"  # card processing suspended, terms off
NOTERMS = "99999999-8888-7777-6666-555555555555"   # terms off only

SHEET = "/api/v1/pos/register/close-sheet"
CLOSE = "/api/v1/pos/register/close"
OPEN = "/api/v1/pos/register/open"
DRAWER = "/api/v1/pos/register/drawer-cash"

STORE = {HOUSE: "B-1115", EXTERNAL: "L-01", NOTERMS: "V-01"}
#: A short, DISTINCT key per tenant. Deriving one from the uuid's last characters collided for two of
#: these orgs and silently double-counted one tenant's payments into another's sheet — the exact
#: cross-tenant confusion these tests exist to catch, found in the fixture first.
TAG = {HOUSE: "ho", EXTERNAL: "ex", NOTERMS: "nt"}
SESSION = {HOUSE: "sess-house", EXTERNAL: "sess-ext", NOTERMS: "sess-noterms"}
OPENED = "2026-12-19T09:00:00+00:00"
FLOAT = 200.00

#: Each tenant's own declaration, on its own `pos.pos_settings` rows. Deliberately different.
SETTINGS = [
    {"org_id": EXTERNAL, "store_code": None, "key": tv.SUSPEND_CARDS_KEY, "value": True},
    {"org_id": EXTERNAL, "store_code": None, "key": tv.TERMS_ENABLED_KEY, "value": False},
    {"org_id": NOTERMS, "store_code": None, "key": tv.TERMS_ENABLED_KEY, "value": False},
]

SESSIONS = [
    {"id": SESSION[org], "org_id": org, "store_code": STORE[org], "register_number": 1,
     "status": "open", "opened_by": "E240", "opened_at": OPENED, "opening_float": FLOAT,
     "opening_denominations": None, "closing_tenders": None}
    for org in (HOUSE, EXTERNAL, NOTERMS)
]

#: The same day at every tenant: cash, an integrated card sale, a check and a sale on account.
SALES = [{"id": f"sale-{TAG[org]}", "org_id": org, "store_code": STORE[org],
          "created_at": "2026-12-19T13:00:00+00:00", "status": "completed"}
         for org in (HOUSE, EXTERNAL, NOTERMS)]
PAYMENTS = []
for _org in (HOUSE, EXTERNAL, NOTERMS):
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
#: A voided sale at the house store, which must reach no leg of any sheet.
SALES.append({"id": "sale-void", "org_id": HOUSE, "store_code": STORE[HOUSE],
              "created_at": "2026-12-19T14:00:00+00:00", "status": "voided"})
PAYMENTS.append({"id": "p-void", "sale_id": "sale-void", "payment_method": "cash", "amount": 999.00})


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    """Every POS read pointed at the double and the sign-in gate lifted, with a recorder in place of
    `pos.close_register`. The RPC is plpgsql and is proved by migration 1172; what is under test here
    is WHAT IT IS HANDED."""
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
    closed = []
    fake_supabase.seed_rpc("pos.close_register",
                           lambda params: (closed.append(params) or
                                           {"id": params.get("p_session"), "status": "closed"}))
    opened = []
    fake_supabase.seed_rpc("pos.open_register",
                           lambda params: (opened.append(params) or
                                           {"id": "new-sess", "status": "open"}))
    fake_supabase.closed, fake_supabase.opened = closed, opened
    yield fake_supabase
    app_module.dependency_overrides.clear()


def ask(api_client, org):
    r = api_client.get(SHEET, params={"org_id": org, "session_id": SESSION[org]})
    assert r.status_code == 200, r.text
    return r.json()


def rows(body):
    return {r["key"]: r for r in body["rows"]}


def drawer_key():
    return rc.drawer_keys(tv.offered({}))[0]


# ── the routes exist where they are documented ────────────────────────────────────────────────────
def test_the_close_sheet_route_is_registered(app_module):
    from app.core.path_redact import route_templates
    assert SHEET in set(route_templates(app_module))


# ── §A. the sheet is each tenant's OWN vocabulary ─────────────────────────────────────────────────
@pytest.mark.parametrize("org", [HOUSE, EXTERNAL, NOTERMS])
def test_A1_every_tenant_gets_a_sheet_built_from_its_own_declared_tenders(wired, api_client, org):
    """The 2026-10-30 rule: measured against each tenant's own declaration, never the house's."""
    body = ask(api_client, org)
    cfg = {s["key"]: s["value"] for s in SETTINGS if s["org_id"] == org}
    assert [r["key"] for r in body["rows"]] == [t["key"] for t in tv.offered(cfg)]


def test_A2_a_tenant_with_card_processing_suspended_is_not_asked_for_an_integrated_card_count(
        wired, api_client):
    keys = set(rows(ask(api_client, EXTERNAL)))
    assert "credit_card" not in keys and "debit_card" not in keys
    assert "card_external" in keys, "its own external-terminal leg IS asked for"


def test_A3_and_the_house_tenant_still_has_it(wired, api_client):
    assert "credit_card" in rows(ask(api_client, HOUSE))


def test_A4_one_tenants_vocabulary_never_reaches_anothers_sheet(wired, api_client):
    """Nothing declared means nothing identified — never a silent fall back to another tenant's
    words (owner directive 2026-10-30)."""
    assert set(rows(ask(api_client, HOUSE))) != set(rows(ask(api_client, EXTERNAL)))


# ── §B. the expected figures come from the SERVER ─────────────────────────────────────────────────
def test_B1_the_drawer_leg_carries_the_opening_declaration(wired, api_client):
    body = ask(api_client, HOUSE)
    assert body["opening_float"] == pytest.approx(FLOAT)
    assert rows(body)[drawer_key()]["expected"] == pytest.approx(FLOAT + 155.50)


def test_B2_and_no_other_leg_does(wired, api_client):
    """Every non-drawer leg is exactly the day's payments on it — the float is added once, to one
    leg. A float added to every leg would read as a balanced register that is $200 a leg short."""
    taken = {"cash": 155.50, "credit_card": 420.00, "check": 60.00, "terms": 250.00,
             "debit_card": 0.0, "card_external": 0.0}
    for key, row in rows(ask(api_client, HOUSE)).items():
        if key != drawer_key():
            assert row["expected"] == pytest.approx(taken[key])


def test_B3_a_voided_sale_reaches_no_leg(wired, api_client):
    """$999.00 of voided cash must not raise what the drawer is expected to hold."""
    assert ask(api_client, HOUSE)["drawer_expected"] == pytest.approx(355.50)


def test_B4_nothing_is_counted_until_a_human_counts_it(wired, api_client):
    body = ask(api_client, HOUSE)
    assert all(r["counted"] is None and r["variance"] is None for r in body["rows"])
    assert body["counted_all"] is False


def test_B5_drawer_cash_and_the_close_sheet_agree(wired, api_client):
    """They were two derivations of one question before §POS-22; one home now answers both."""
    d = api_client.get(DRAWER, params={"org_id": HOUSE, "session_id": SESSION[HOUSE]}).json()
    assert d["cash"] == pytest.approx(ask(api_client, HOUSE)["drawer_expected"])


def test_B6_money_that_settles_later_is_shown_and_not_counted(wired, api_client):
    row = rows(ask(api_client, HOUSE))["terms"]
    assert row["countable"] is False
    assert row["expected"] == pytest.approx(250.00), "silence would read as 'none'"


def test_B7_a_tender_the_org_switched_off_still_reports_its_money(wired, api_client):
    """Switching a tender off does not unring the sales — a short drawer must not look balanced."""
    taken = {r["key"]: r["taken"] for r in ask(api_client, EXTERNAL)["unrecognised"]}
    assert taken.get("credit_card") == pytest.approx(420.00)
    assert taken.get("terms") == pytest.approx(250.00)


# ── §C. the close hands over counts and never an expected figure ──────────────────────────────────
def _close(api_client, org, tenders, counted=None, notes=None):
    body = {"session_id": SESSION[org], "tenders": tenders}
    if counted is not None:
        body["counted"] = counted
    if notes:
        body["notes"] = notes
    return api_client.post(CLOSE, params={"org_id": org}, json=body)


def test_C1_the_counts_reach_the_rpc_with_the_drawer_named(wired, api_client):
    r = _close(api_client, HOUSE, {drawer_key(): 355.50, "credit_card": 420.00})
    assert r.status_code == 200, r.text
    sent = wired.closed[-1]
    assert sent["p_tenders"] == {drawer_key(): 355.50, "credit_card": 420.00}
    assert sent["p_drawer_key"] == drawer_key()
    assert r.json()["tenders_recorded"] is True


def test_C2_no_expected_figure_is_ever_sent(wired, api_client):
    """A client that could assert what the drawer should hold could close any variance it liked."""
    _close(api_client, HOUSE, {drawer_key(): 1.00})
    assert not any(k.startswith("p_expected") or k == "closing_expected" for k in wired.closed[-1])


def test_C3_the_drawer_count_becomes_the_cash_figure_the_register_has_always_sent(wired, api_client):
    _close(api_client, HOUSE, {drawer_key(): 355.50})
    assert wired.closed[-1]["p_counted"] == pytest.approx(355.50)


def test_C4_an_explicit_counted_still_wins_so_every_existing_caller_is_unchanged(wired, api_client):
    _close(api_client, HOUSE, None, counted=301.00)
    assert wired.closed[-1]["p_counted"] == pytest.approx(301.00)
    assert "p_tenders" not in wired.closed[-1], "a close with no sheet is byte-identical to before"


def test_C5_a_count_for_a_tender_this_org_does_not_offer_never_reaches_the_database(
        wired, api_client):
    _close(api_client, EXTERNAL, {drawer_key(): 355.50, "credit_card": 420.00})
    assert "credit_card" not in wired.closed[-1]["p_tenders"], \
        "the org suspended integrated cards — a count for one is not its count"


def test_C6_a_negative_count_is_refused_with_a_sentence_not_a_500(wired, api_client):
    r = _close(api_client, HOUSE, {drawer_key(): -5})
    assert r.status_code == 400
    assert "negative" in r.json()["detail"]
    assert not wired.closed, "nothing may reach the database on a refused close"


def test_C7_a_count_for_money_that_settles_later_is_dropped(wired, api_client):
    _close(api_client, HOUSE, {drawer_key(): 355.50, "terms": 250.00})
    assert "terms" not in wired.closed[-1]["p_tenders"]


# ── §D. the store bound is asked of the RECORD (§POS-21) ──────────────────────────────────────────
def _scoped(monkeypatch, keys):
    monkeypatch.setattr("app.modules.pos.router._caller_store_keyset", lambda *a, **k: set(keys))


def test_D1_a_caller_outside_the_sessions_store_span_gets_no_sheet(wired, api_client, monkeypatch):
    _scoped(monkeypatch, {"SOMEWHERE-ELSE"})
    r = api_client.get(SHEET, params={"org_id": HOUSE, "session_id": SESSION[HOUSE]})
    assert r.status_code == 403


def test_D2_and_cannot_close_it_either(wired, api_client, monkeypatch):
    _scoped(monkeypatch, {"SOMEWHERE-ELSE"})
    assert _close(api_client, HOUSE, {drawer_key(): 1}).status_code == 403
    assert not wired.closed


def test_D3_a_cashier_granted_that_store_is_served(wired, api_client, monkeypatch):
    _scoped(monkeypatch, {STORE[HOUSE]})
    assert api_client.get(SHEET, params={"org_id": HOUSE,
                                         "session_id": SESSION[HOUSE]}).status_code == 200


def test_D4_a_session_that_does_not_exist_is_404_and_names_nothing(wired, api_client):
    r = api_client.get(SHEET, params={"org_id": HOUSE, "session_id": "no-such-session"})
    assert r.status_code == 404
    assert STORE[HOUSE] not in r.text


def test_D5_one_tenant_cannot_read_anothers_session(wired, api_client):
    r = api_client.get(SHEET, params={"org_id": EXTERNAL, "session_id": SESSION[HOUSE]})
    assert r.status_code == 404, "an org_id that does not own the session finds no row"


# ── §E. the cash declared at the beginning of the day ─────────────────────────────────────────────
def test_E1_the_open_records_the_declared_float_and_its_denominations(wired, api_client):
    r = api_client.post(OPEN, params={"org_id": HOUSE},
                        json={"store_code": STORE[HOUSE], "register_number": 1,
                              "opening_float": 200.00, "denominations": {"b20": 10}})
    assert r.status_code == 200, r.text
    sent = wired.opened[-1]
    assert sent["p_float"] == pytest.approx(200.00)
    assert sent["p_denominations"] == {"b20": 10}
    assert sent["p_employee"] == "E240", "who declared it is the CALLER, never a body field"


def test_E2_an_open_with_no_store_is_refused(wired, api_client):
    assert api_client.post(OPEN, params={"org_id": HOUSE},
                           json={"opening_float": 10}).status_code == 400
