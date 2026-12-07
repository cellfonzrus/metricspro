"""Integration: a login row that EXISTS may be operated, whatever the offer catalogue shows
(index §COMMCALC-101, owner report 2026-12-07).

Owner, 02:45 UTC: *"not able to initiate live login for the team portal to pull reports for ny
logistics"*. Read off production: his two clicks at 02:44 went to `POST /login/start` — the BLIND
automated sign-in — and there were **zero** calls to `/live-login/start`. The row then stored the
automated path's own refusal, *"an automated sign-in cannot complete it. Open the live login and pass
the check once"*: an error naming a button the page had decided not to draw.

THE CLASS. "Is this connector OFFERED to this tenant?" and "may this login row that ALREADY EXISTS
be operated?" are different questions. The 🔴 Live login button asked the first, through
`useConnectors().byKey(processor)`, which searches the tenant-VISIBLE rows alone. NY LOGISTICS
declares no POS and its carrier sits on no house row, so that list is EMPTY for it and **all five**
of its existing logins lost the button — including a `needs_2fa` one, which has no other way to be
handed a code. The BACKEND act never asked that question at all, so the surface was refusing what the
platform permits.

What only the wiring can prove, and what a unit test over the predicate cannot:

  · ★ the LIST endpoint the page renders from actually carries the answer, per row — the defect was
    a surface deriving it for itself from a payload that answers a different question;
  · ★ a tenant with NOTHING in its offer catalogue (the owner's shape) still gets `offered: True` on
    an existing portal login — this is the regression that reproduces the report;
  · a kind with no sign-in page (a mailbox, an FTP drop) is still refused, and SAYS WHY, so the fix
    is not "show the button always";
  · ★ cross-tenant: each tenant's own declarations decide its own rows and one tenant's answer never
    moves because of another's (the 2026-10-30 rule);
  · the act itself is reachable and gated, so a drawn button is not a new way in.
"""
import pytest

from app.modules.commcalc import connector_registry as CR

#: The house org, which declares a POS and is offered connectors.
ORG_HOUSE = "00000000-0000-0000-0000-000000000001"
#: NY LOGISTICS — no POS declared, carrier on no house row, so its offer catalogue is EMPTY.
ORG_NYLOG = "ba084e25-adcf-4d4d-9cc5-d3728775513f"

LIST_PATH = "/api/v1/commcalc/data-sources"
START_PATH = "/api/v1/commcalc/data-sources/{sid}/live-login/start"
TABLE = "commcalc.data_source"


def _login(org, sid, processor, url="https://portal.example.com/Reports.aspx"):
    return {"id": sid, "org_id": org, "label": "Team Portal %s" % sid, "processor": processor,
            "portal_url": url, "username": "operator", "password": "enc:v1:x", "enabled": True}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    monkeypatch.setattr("app.modules.commcalc.router._require_import_admin", lambda *_a, **_k: None)
    fake_supabase.seed(TABLE, [
        # the owner's row: a registered PORTAL connector, in the tenant that is offered nothing
        _login(ORG_NYLOG, "nylog-portal", "pos_report"),
        # its sibling, sitting on a second factor it cannot be handed without the live login
        _login(ORG_NYLOG, "nylog-billing", "supplier_invoice"),
        # a kind with no sign-in page at all, in the SAME tenant
        _login(ORG_NYLOG, "nylog-mailbox", "mailbox", url=""),
        # the house org's own portal login
        _login(ORG_HOUSE, "house-portal", "b2bsoft"),
    ])
    return fake_supabase


def _rows(api_client, org):
    res = api_client.get(LIST_PATH, params={"org_id": org})
    assert res.status_code == 200, res.text
    return {r["id"]: r for r in (res.json().get("sources") or [])}


# ── 1. the page's own payload carries the answer ──────────────────────────────────────────────────
def test_the_list_endpoint_answers_per_row_instead_of_leaving_it_to_the_page(api_client, wired):
    """The defect was a SURFACE deriving this from a payload about something else. The row must
    carry it, with the sentence a refusal is explained by."""
    rows = _rows(api_client, ORG_NYLOG)
    assert rows, "the list returned no rows at all"
    for sid, row in rows.items():
        assert isinstance(row.get("live_login"), dict), "%s carries no live_login answer" % sid
        assert isinstance(row["live_login"].get("offered"), bool)
        assert str(row["live_login"].get("why") or "").strip(), "%s refuses/offers in silence" % sid


# ── 2. ★ THE REGRESSION — the owner's tenant and the owner's row ──────────────────────────────────
def test_a_tenant_offered_nothing_keeps_the_live_login_on_a_login_it_already_has(api_client, wired):
    """★ Reproduces the 2026-12-07 report. NY LOGISTICS' offer catalogue is empty, and that must not
    take the button off a row that is already configured, credentialled and being operated."""
    payload = _empty_catalogue_premise()
    assert payload["connectors"] == [], (
        "the premise of this regression is gone: this tenant is now offered connectors, so the test "
        "no longer exercises the empty-catalogue shape that caused the report")
    rows = _rows(api_client, ORG_NYLOG)
    assert rows["nylog-portal"]["live_login"]["offered"] is True
    assert rows["nylog-billing"]["live_login"]["offered"] is True


def test_the_sibling_paths_are_fixed_too_not_just_the_row_that_was_reported(api_client, wired):
    """CLAUDE.md: a defect is never repaired for the row that happened to surface it. Every existing
    portal login in the reporting tenant is offered its live login, not only the Team Portal."""
    rows = _rows(api_client, ORG_NYLOG)
    portals = [sid for sid, r in rows.items() if r["processor"] != "mailbox"]
    assert len(portals) >= 2
    assert all(rows[sid]["live_login"]["offered"] is True for sid in portals)


# ── 3. it is not "show the button always" ─────────────────────────────────────────────────────────
def test_a_kind_with_no_sign_in_page_is_still_refused_and_says_why(api_client, wired):
    row = _rows(api_client, ORG_NYLOG)["nylog-mailbox"]
    assert row["live_login"]["offered"] is False
    assert "mailbox" in row["live_login"]["why"]


# ── 4. ★ cross-tenant (the 2026-10-30 rule) ───────────────────────────────────────────────────────
def test_each_tenant_gets_its_own_answer_and_neither_moves_the_other(api_client, wired):
    """★ The answer must be reached from the ROW, so a tenant that declares everything and a tenant
    that declares nothing both get True on their own portal login, and neither leaks into the other."""
    house = _rows(api_client, ORG_HOUSE)
    nylog = _rows(api_client, ORG_NYLOG)
    assert set(house) == {"house-portal"}, "a tenant's list reached another tenant's logins"
    assert set(nylog) == {"nylog-portal", "nylog-billing", "nylog-mailbox"}
    assert house["house-portal"]["live_login"]["offered"] is True
    assert nylog["nylog-portal"]["live_login"]["offered"] is True
    # and the WORDS are the row's own kind, never the other tenant's vocabulary
    assert house["house-portal"]["live_login"]["why"] == nylog["nylog-portal"]["live_login"]["why"]


# ── 5. a drawn button is not a new way in ─────────────────────────────────────────────────────────
def test_the_act_is_registered_and_gated(app_module, api_client, fake_supabase, monkeypatch):
    from app.core.path_redact import route_templates
    assert START_PATH in set(route_templates(app_module))
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    fake_supabase.seed(TABLE, [_login(ORG_NYLOG, "nylog-portal", "pos_report")])
    res = api_client.post(START_PATH.format(sid="nylog-portal"), params={"org_id": ORG_NYLOG},
                          json={})
    assert res.status_code in (401, 403, 503), res.text


def _empty_catalogue_premise():
    """What NY LOGISTICS' registry read returns: the house rows, and a declaration naming no POS and
    a carrier no house row scopes to. Spelled as the DECLARATION, not as an expected output, so the
    premise check below measures the registry's own predicate rather than a shape invented here."""
    decl = {"pos": [], "pos_source": "unknown", "carriers": ["upsstore"],
            "carrier_source": "carrier_rows", "vertical": "ups_store",
            "vertical_source": "tenant_vertical", "uses_carriers": False,
            "reasons": ["no POS declared", "this kind of business runs no carrier"]}
    return CR.payload(CR.house_mirror(), True, decl, {}, ORG_NYLOG)
