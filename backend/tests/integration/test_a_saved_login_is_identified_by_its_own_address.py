"""Integration: a saved login's connector is identified from the ROW, so a vendor portal belonging
to another carrier is not offered in full (index §COMMCALC-109, owner report 2026-12-08).

Owner, 03:25 UTC, with the VidaPay sign-in URL pasted above it: *"should not be showing in cellfonz
rus as it is boost"*.

Measured on production before anything was written: the registry ALREADY answered correctly —
`scope_of(client, <Cellfonz>, "vidapay")` returns `applies False, miss "carrier"`, because that
tenant declares `boost` and the house `vidapay` row is scoped to `total`. The card showed because the
`connector_instances` row the page renders carries `sweep_kind = "manual"` — the placeholder
`POST /commcalc/connectors` defaults to — and the list asked the registry about THAT. `manual` names
no connector, so the "a tenant-defined connector is never withheld" branch drew the card in full:
2FA badge, Run now, report form.

THE CLASS: a row's DISPATCH KIND is not its IDENTITY. What only the wiring can prove, and a unit test
over the predicate cannot:

  · ★ the LIST endpoint the page renders from carries the answer per row, computed from the row —
    the defect was a surface answering from a field that means something else;
  · ★ the owner's own row shape (placeholder kind, the VidaPay sign-in address) reads
    `applies: false` on a Boost tenant — the regression that reproduces the report;
  · ★ the same shape still reads `applies: true` on the tenant that declares that carrier, so the
    fix is not "hide VidaPay";
  · a row the registry knows nothing about is still never withheld, and a row whose kind DOES name a
    connector is unaffected;
  · ★ cross-tenant: each tenant's own declaration decides its own rows and neither moves the other
    (the project's 2026-10-30 rule);
  · the not-applicable row is still RETURNED, never dropped (owner 2026-09-21) — the page collapses
    it to one line that says so, and only the operator deletes a stored row.
"""
import pytest

from app.modules.commcalc import connector_registry as CR

#: Cellfonz R Us — the house org, which declares POS b2bsoft and carrier boost.
ORG_BOOST = "00000000-0000-0000-0000-000000000001"
#: Luxelink — declares the carrier the VidaPay portal is scoped to.
ORG_TOTAL = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"

LIST_PATH = "/api/v1/commcalc/connectors"
INSTANCES = "commcalc.connector_instances"
CARRIERS = "commcalc.carrier"
POS_PROFILE = "commcalc.pos_profile"

#: The owner's row as production holds it: the placeholder kind, the long sign-in URL on a SUBDOMAIN.
OWNER_URL = ("https://id.vidapaycrm.com/Account/Login?ReturnUrl=%2Fconnect%2Fauthorize%2Fcallback"
             "%3Fclient_id%3Dlegacy-crm%26response_type%3Dcode")


def _instance(org, iid, vendor, kind, url, **kw):
    row = {"id": iid, "org_id": org, "vendor_name": vendor, "label": "", "sweep_kind": kind,
           "portal_url": url, "auth_type": "form", "twofa_status": "needs_setup",
           "automatable": True, "enabled": False, "config_table": None, "sort_order": 100,
           "carrier_id": None}
    row.update(kw)
    return row


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    # the DECLARATION both tenants are measured against — each tenant's own POS row and carrier row,
    # never a shape invented here (report_kinds.tenant_declaration is the one reader)
    fake_supabase.seed(POS_PROFILE, [
        {"org_id": ORG_BOOST, "pos_key": "b2bsoft", "is_active": True},
        {"org_id": ORG_TOTAL, "pos_key": "b2bsoft", "is_active": True},
    ])
    fake_supabase.seed(CARRIERS, [
        {"id": "car-boost", "org_id": ORG_BOOST, "name": "Boost Mobile", "code": "boost"},
        {"id": "car-total", "org_id": ORG_TOTAL, "name": "Total Wireless", "code": None},
    ])
    fake_supabase.seed(INSTANCES, [
        # ★ the owner's row, on the tenant that declares another carrier
        _instance(ORG_BOOST, "boost-vida", "Vida Pay", "manual", OWNER_URL),
        # a row the registry knows nothing about — the tenant's own connector
        _instance(ORG_BOOST, "boost-own", "Yoobic", "manual", "https://app.yoobic.com/"),
        # a row whose KIND names a connector this tenant does declare
        _instance(ORG_BOOST, "boost-b2b", "B2B Soft", "b2b", "https://wsreports.b2bsoft.com",
                  config_table="b2b_sweep_config"),
        # ★ the same portal, on the tenant that DOES declare that carrier
        _instance(ORG_TOTAL, "total-vida", "Viday Pay", "manual",
                  "https://www.vidapaycrm.com/Reports.aspx"),
    ])
    return fake_supabase


def _rows(api_client, org):
    res = api_client.get(LIST_PATH, params={"org_id": org})
    assert res.status_code == 200, res.text
    body = res.json()
    assert isinstance(body, list), body
    return {r["id"]: r for r in body}


# ── 1. the page's own payload carries the answer, per row ─────────────────────────────────────────
def test_the_list_endpoint_answers_per_row_instead_of_leaving_it_to_the_page(api_client, wired):
    rows = _rows(api_client, ORG_BOOST)
    assert rows, "the list returned no rows at all"
    for iid, row in rows.items():
        sc = row.get("connector_scope")
        assert isinstance(sc, dict), "%s carries no connector_scope" % iid
        assert isinstance(sc.get("applies"), bool), "%s does not answer applies" % iid
        assert "identified_by" in sc, "%s does not say how it was identified" % iid


# ── 2. ★ THE REGRESSION — the owner's row on the owner's tenant ───────────────────────────────────
def test_a_vendor_portal_for_another_carrier_is_not_offered_to_this_tenant(api_client, wired):
    """★ Reproduces the 2026-12-08 report: a saved login on the placeholder dispatch kind, pointing at
    a portal the registry scopes to a carrier this tenant does not declare."""
    row = _rows(api_client, ORG_BOOST)["boost-vida"]
    sc = row["connector_scope"]
    assert sc["applies"] is False, sc
    assert sc["registered"] is True and sc["key"] == "vidapay", sc
    assert sc["miss"] == "carrier", sc
    assert sc["identified_by"] == "address", sc
    assert str(sc.get("why") or "").strip(), "it is withheld in silence"


def test_the_not_applicable_row_is_still_returned_never_dropped(api_client, wired):
    """Owner 2026-09-21: a stored row is never made invisible. The page collapses it to one line that
    says so; deleting somebody's row is the operator's act, not a read's."""
    assert "boost-vida" in _rows(api_client, ORG_BOOST)


# ── 3. it is not "hide this vendor" ───────────────────────────────────────────────────────────────
def test_the_same_portal_still_applies_to_the_tenant_that_declares_that_carrier(api_client, wired):
    row = _rows(api_client, ORG_TOTAL)["total-vida"]
    assert row["connector_scope"]["applies"] is True, row["connector_scope"]
    assert row["connector_scope"]["key"] == "vidapay"


def test_a_connector_the_registry_does_not_know_is_still_never_withheld(api_client, wired):
    sc = _rows(api_client, ORG_BOOST)["boost-own"]["connector_scope"]
    assert sc["applies"] is True and sc["registered"] is False, sc
    assert sc["identified_by"] is None, sc


def test_a_row_whose_kind_names_a_connector_is_unaffected(api_client, wired):
    sc = _rows(api_client, ORG_BOOST)["boost-b2b"]["connector_scope"]
    assert sc["applies"] is True and sc["key"] == "b2bsoft", sc
    assert sc["identified_by"] == "kind", sc


# ── 4. ★ cross-tenant (the project's 2026-10-30 rule) ─────────────────────────────────────────────
def test_each_tenant_gets_its_own_answer_and_neither_moves_the_other(api_client, wired):
    boost, total = _rows(api_client, ORG_BOOST), _rows(api_client, ORG_TOTAL)
    assert set(boost) == {"boost-vida", "boost-own", "boost-b2b"}, "a tenant's list reached another's rows"
    assert set(total) == {"total-vida"}
    assert boost["boost-vida"]["connector_scope"]["applies"] is False
    assert total["total-vida"]["connector_scope"]["applies"] is True
    # the SAME registered connector, two opposite answers, each from its own tenant's declaration
    assert boost["boost-vida"]["connector_scope"]["key"] == total["total-vida"]["connector_scope"]["key"]


# ── 5. the identity itself reads no declaration ───────────────────────────────────────────────────
def test_identity_is_settled_before_any_declaration_is_consulted():
    """The cross-tenant property asserted at the predicate: the same row identifies the same way
    whatever the tenant declares, so no declaration can reach another tenant's answer."""
    rows = CR.house_mirror()
    row = {"sweep_kind": "manual", "portal_url": OWNER_URL}
    keys = {CR.instance_slug(rows, row)}
    for decl in ({"pos": ["b2bsoft"], "carriers": ["boost"]},
                 {"pos": ["b2bsoft"], "carriers": ["total"]},
                 {"pos": [], "carriers": []}, {}):
        ctx = {"rows": rows, "declaration": decl, "caps": {}, "org_id": "x"}
        keys.add(CR.scope_for_instance(ctx, row)["key"])
    assert keys == {"vidapay"}, keys
