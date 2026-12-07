"""INTEGRATION: GET /commcalc/month-review and /month-review/pdf through the REAL app.

Owner ask 2026-12-07, of the LuxeLink NY month-over-month pack already delivered by hand:
*"i need this month over momnth pdf in the management dashboard as an on demand pdf in the same
format"* and *"also need the p&l for each store for teh last 4 months"*.

Real routing, real middleware, the real endpoint bodies, over the in-memory database double with
conftest blocking every outbound socket. There is no staging Supabase, so "integration" here means
the app, not a real database (docs/TESTING.md). The pure fold, the comparability floors and the
PDF payload are proved DB-free in `backend/harness_month_review.py`; what only the app can prove
is below.

WHAT THIS PINS, and why each would otherwise be a live defect:

  · THE GATE IS ON THE SERVER, on BOTH routes. A tile that is hidden is not access control, and a
    route that answers in BYTES is where a scope leak reaches furthest because nothing downstream
    reads inside a PDF. A rep, a company-wide-but-not-admin login and an unauthenticated caller
    are refused on the JSON and on the PDF alike.
  · ONE TENANT'S STORES, MARKETS AND MONEY NEVER REACH ANOTHER'S PACK (project rule 2026-10-30).
    Three tenants with three market vocabularies and three store spellings are seeded, and each
    tenant's pack is checked for every other tenant's words — in the JSON *and* in the PDF bytes.
  · A HALF NOBODY COULD READ SAYS SO, AND NEVER ZERO. With no books seeded the P&L half must come
    back None with a sentence naming why; `with_pl=false` must say it was not asked for. A zero in
    a profit column reads as "measured, and it was nothing", which is the fake-zero class this
    platform treats as a defect.
  · THE WINDOW IS THE LAST N MONTHS, ENDING AT THE ONE ASKED FOR, and a month this report cannot
    parse is refused rather than quietly re-spelled (§CORE-66).
  · THE STANDARD FILTERS BIND THE READ, not the display: a store pick and a market pick each
    narrow the pack, and a market nobody declared yields an empty pack rather than everything.
"""
import json
import pytest

PACK = "/api/v1/commcalc/month-review"
PDF = "/api/v1/commcalc/month-review/pdf"

HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "00000000-0000-0000-0000-0000000000b2"
ORG_C = "00000000-0000-0000-0000-0000000000b3"
TENANTS = [HOUSE, ORG_B, ORG_C]

#: The month asked for. A four-month window ends here and reaches back to September.
PERIOD = "2026-12"
WINDOW = ["2026-09", "2026-10", "2026-11", "2026-12"]

#: Each tenant's own market vocabulary and store spellings — chosen so a leak is unmistakable.
OWN_MARKETS = {
    HOUSE: {"Queens": ["B-1598"], "Brooklyn": ["B-2101"]},
    ORG_B: {"New York": ["LUX-NY-NOSTRAND"], "Chicago": ["LUX-CHI-KEDZIE"]},
    ORG_C: {"Harbor District": ["VZ-900"]},
}
#: A word that appears in NO other tenant's fixture, carried on a product line, so a leak that
#: escapes the market names is still caught in the PDF bytes.
OWN_WORD = {HOUSE: "Queensway", ORG_B: "Nostrandia", ORG_C: "Harborline"}

ADMIN, MANAGER, REP = "admin", "market_manager", "rep"


def _codes(org):
    return [c for codes in OWN_MARKETS[org].values() for c in codes]


def _first_market(org):
    return sorted(OWN_MARKETS[org])[0]


def _second_market(org):
    rest = sorted(OWN_MARKETS[org])[1:]
    return rest[0] if rest else None


def _roles():
    rows = []
    for i, org in enumerate(TENANTS):
        rows += [
            {"id": f"r{i}a", "org_id": org, "name": ADMIN,
             "permissions": {"scope": "all", "modules": ["admin", "commissions"]}},
            {"id": f"r{i}m", "org_id": org, "name": MANAGER,
             "permissions": {"scope": "all", "modules": ["commissions"]}},
            {"id": f"r{i}r", "org_id": org, "name": REP, "permissions": {"scope": "self"}},
        ]
    return rows


def _app_users():
    rows = []
    for i, org in enumerate(TENANTS):
        for who in (ADMIN, MANAGER, REP):
            rows.append({"id": f"u{i}{who}", "org_id": org, "auth_id": f"{i}-{who}",
                         "employee_id": f"E{i}{who}", "role": who, "is_active": True,
                         "full_name": f"{who} of {org[-2:]}", "email": f"{i}{who}@example.com"})
    return rows


def _stores():
    rows = []
    for org in TENANTS:
        for market, codes in OWN_MARKETS[org].items():
            for code in codes:
                rows.append({"org_id": org, "store_code": code, "address": f"{code} Street",
                             "market": market, "is_active": True})
    return rows


def _line(org, store, period, trans_id, **kw):
    """One POS line in a tenant's own words. `department`/`category` are the tenant's vocabulary,
    which is exactly what must not be answered out of another tenant's declaration."""
    row = {"org_id": org, "period": period, "trans_id": trans_id, "id": f"{org[-2:]}{trans_id}",
           "store": store, "trans_date": f"{period}-04", "salesperson": "Arora, Tanish",
           "department": "Handsets", "category": "Phones",
           "product_desc": f"moto g play {OWN_WORD[org]}", "contract_type": "Activation",
           "tender_type": "Cash", "ext_price": 100.0, "gp": 20.0, "voided": None,
           "trans_type": "Sale", "mdn": "2155550143", "serial_1": "SN1"}
    row.update(kw)
    return row


def _feed():
    """Every tenant trades in every store, in every month of the window — so a bound that is only
    checked where the data is absent cannot pass vacuously."""
    rows = []
    for org in TENANTS:
        for store in _codes(org):
            for m in WINDOW:
                rows.append(_line(org, store, m, f"T-{store}-{m}"))
                rows.append(_line(org, store, m, f"A-{store}-{m}", department="Accessories",
                                  category="Accessories", ext_price=40.0, gp=12.0,
                                  product_desc=f"Case {OWN_WORD[org]}", contract_type=""))
    return rows


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """Three tenants, each with its own markets, stores, feed words and three logins."""
    import app.modules.core.router as core_router
    from app.modules.commcalc import router as commcalc_router

    for mod in ("app.modules.commcalc.router.get_supabase",
                "app.modules.commcalc.router.sb",
                "app.modules.storeops.router.get_supabase",
                "app.modules.asset.router.sb"):
        monkeypatch.setattr(mod, lambda: fake_supabase, raising=False)
    monkeypatch.setattr(core_router, "sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr(core_router, "get_supabase", lambda: fake_supabase, raising=False)
    holder = {"auth": f"0-{ADMIN}"}
    monkeypatch.setattr(core_router, "_uid_from_token", lambda *a, **k: holder["auth"])
    for name in ("_ACFG_CACHE", "_CFG_CACHE"):
        cache = getattr(commcalc_router, name, None)
        if isinstance(cache, dict):
            cache.clear()

    fake_supabase.seed("storeops.roles", _roles())
    fake_supabase.seed("storeops.app_users", _app_users())
    fake_supabase.seed("storeops.stores", _stores())
    fake_supabase.seed("storeops.tenants", [{"org_id": o} for o in TENANTS])
    fake_supabase.seed("commcalc.daily_sales_feed", _feed())
    # EACH TENANT DECLARES ITS OWN VOCABULARY (owner directive 2026-10-30). The house default is
    # deliberately not relied on here: a test that leans on it is a test of one tenant's POS labels
    # dressed up as a test of the feature.
    fake_supabase.seed("commcalc.accessory_config",
                       [{"org_id": o, "departments": ["Accessories"],
                         "categories": ["Accessories"], "product_keywords": [],
                         "box_departments": ["Handsets"], "setup_fee_keywords": []}
                        for o in TENANTS])
    fake_supabase.holder = holder
    return fake_supabase


def _as(wired, org, who):
    wired.holder["auth"] = f"{TENANTS.index(org)}-{who}"
    return {"authorization": "Bearer t", "x-active-org": org}


def _get(api_client, wired, org, who=ADMIN, path=PACK, **params):
    return api_client.get(path, params={"org_id": org, "period": PERIOD, **params},
                          headers=_as(wired, org, who))


def _pack(api_client, wired, org, who=ADMIN, **params):
    r = _get(api_client, wired, org, who, **params)
    assert r.status_code == 200, r.text
    return r.json()


# ── the routes exist where they are documented ────────────────────────────────────────────────────
def test_the_routes_are_registered_at_their_documented_paths(app_module):
    # `app.routes` is NOT flat in this FastAPI — including a router leaves one container in its
    # place — so the route table is read through its ONE home rather than walked again here.
    from app.core.path_redact import route_templates
    templates = set(route_templates(app_module))
    assert PACK in templates and PDF in templates


# ── §A the gate is on the server, on both routes ──────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
@pytest.mark.parametrize("path", [PACK, PDF])
def test_A1_an_administrator_may_open_the_pack_and_the_pdf(wired, api_client, org, path):
    assert _get(api_client, wired, org, ADMIN, path=path).status_code == 200


@pytest.mark.parametrize("path", [PACK, PDF])
def test_A2_a_store_scoped_rep_is_refused_on_both_routes(wired, api_client, path):
    r = _get(api_client, wired, HOUSE, REP, path=path)
    assert r.status_code == 403
    assert "administrator" in r.json()["detail"].lower()


@pytest.mark.parametrize("path", [PACK, PDF])
def test_A3_a_company_wide_reporting_scope_is_not_the_administrator_tier(wired, api_client, path):
    """The same ruling the Weekly Performance Review carries, because it is the same gate: a
    company-wide REPORTING scope does not make somebody an administrator of a per-store money
    pack. This login manages no market either, so it is told that rather than handed an empty one."""
    r = _get(api_client, wired, HOUSE, MANAGER, path=path)
    assert r.status_code == 403
    assert "market" in r.json()["detail"].lower()


@pytest.mark.parametrize("path", [PACK, PDF])
def test_A4_an_unauthenticated_caller_is_refused(wired, api_client, path):
    wired.holder["auth"] = None
    assert api_client.get(path, params={"org_id": HOUSE, "period": PERIOD}).status_code == 403


# ── §B no tenant's words reach another tenant's pack ──────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_B1_each_tenants_pack_holds_its_own_stores_and_markets_only(wired, api_client, org):
    pack = _pack(api_client, wired, org)
    labels = " ".join(str(r.get("label") or "") + str(r.get("store_code") or "")
                      for r in pack["stores"])
    assert pack["markets"] == sorted(OWN_MARKETS[org]) or pack["markets"] == [], pack["markets"]
    assert pack["stores"], "the fixture trades in every store, so a pack must hold them"
    for other in [o for o in TENANTS if o != org]:
        for code in _codes(other):
            assert code not in labels, f"{other}'s store {code} reached {org}'s pack"
        for market in OWN_MARKETS[other]:
            assert market not in str(pack["markets"]), f"{other}'s market reached {org}'s pack"


@pytest.mark.parametrize("org", TENANTS)
def test_B2_one_tenants_login_reaches_no_other_tenants_pack(wired, api_client, org):
    """The security pass the 2026-10-30 rule requires: a tenant-scoped read is where cross-tenant
    leakage lives, and an administrator of one tenant is still a stranger to the next."""
    for other in [o for o in TENANTS if o != org]:
        # SIGNED IN TO `org`, ASKING FOR `other` — the exact shape the 2026-11-30 security pass
        # found on the Weekly Performance Review: `pick_membership` falls back to the login's own
        # default row when the asked org is not one of its memberships, so without the door's own
        # tenant check an administrator resolved as an admin of their OWN tenant and the pack was
        # then built for the tenant the query named.
        headers = {"authorization": "Bearer t", "x-active-org": other}
        wired.holder["auth"] = f"{TENANTS.index(org)}-{ADMIN}"
        r = api_client.get(PACK, params={"org_id": other, "period": PERIOD}, headers=headers)
        assert r.status_code == 403, f"{org}'s administrator reached {other} ({r.status_code})"
        body = r.text
        for code in _codes(other):
            assert code not in body, f"{org}'s administrator read {other}'s store {code}"
        for market in OWN_MARKETS[other]:
            assert market not in body


@pytest.mark.parametrize("org", TENANTS)
def test_B3_the_pdf_bytes_carry_no_other_tenants_words(wired, api_client, org):
    """A PDF is where a leak reaches furthest, because nothing downstream reads inside it."""
    r = _get(api_client, wired, org, ADMIN, path=PDF)
    assert r.status_code == 200, r.text
    assert r.content[:5] == b"%PDF-", "a browser handed a non-PDF reports a corrupt document"
    assert "attachment" in r.headers.get("content-disposition", "")
    for other in [o for o in TENANTS if o != org]:
        assert OWN_WORD[other].encode() not in r.content
        for market in OWN_MARKETS[other]:
            assert market.encode() not in r.content


# ── §C a half nobody could read says so, and never zero ───────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_C1_every_profit_cell_is_a_figure_or_an_absence_with_a_reason(wired, api_client, org):
    """THE INVARIANT, at the door. No books are seeded, and `profit_by_store` still answers — it
    derives the statement from the same feed — so this is NOT a test that the P&L is missing. It is
    the test that there is no third state: a cell either carries the statement's figures, or it
    carries None WITH a sentence saying why. A 0 standing in for an absence is the fake-zero class,
    and a profit column is the worst place to tell it. The unreadable-month case is pinned DB-free
    in `harness_month_review.py`, where a statement can be made to refuse.
    """
    pack = _pack(api_client, wired, org)
    seen_figure = False
    for row in pack["stores"]:
        for m in pack["months"]:
            cell = row["months"][m]
            if cell["pl"] is None:
                assert cell["pl_net_income"] is None, "the flat key and the block must agree"
                assert cell["pl_reason"], "an absent profit must carry why"
            else:
                assert not cell["pl_reason"], "a measured profit carries no excuse"
                seen_figure = True
    # NON-VACUITY: at least one real statement row, or the loop above proves nothing.
    assert seen_figure, "the fixture produced no statement row for the invariant to hold over"


@pytest.mark.parametrize("org", TENANTS)
def test_C2_with_pl_false_says_it_was_not_asked_for(wired, api_client, org):
    """The sales half alone, quickly — the pack says the P&L was not asked for rather than showing
    zeros or claiming it could not be read."""
    pack = _pack(api_client, wired, org, with_pl="false")
    assert pack["params"]["with_pl"] is False
    reasons = {pack["coverage"]["profit"][m]["reason"] for m in pack["months"]}
    assert all("not asked for" in (r or "") for r in reasons), reasons


@pytest.mark.parametrize("org", TENANTS)
def test_C3_the_sales_half_is_measured_even_when_the_books_are_not(wired, api_client, org):
    """NON-VACUITY for §C1: the pack is not simply empty. The feed was read, so revenue and
    accessories are real figures while the profit half is honestly absent."""
    pack = _pack(api_client, wired, org)
    total = pack["totals"]["months"][pack["latest"]]
    assert (total.get("revenue") or 0) > 0, total
    assert (total.get("accessory_rev") or 0) > 0, total


# ── §D the window ─────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_D1_the_window_is_the_last_four_months_ending_at_the_month_asked_for(
        wired, api_client, org):
    pack = _pack(api_client, wired, org)
    assert pack["months"] == WINDOW
    assert pack["latest"] == "2026-12" and pack["previous"] == "2026-11"
    assert pack["params"]["months"] == 4


@pytest.mark.parametrize("months,expected", [(1, ["2026-12"]), (2, ["2026-11", "2026-12"])])
def test_D2_the_number_of_months_is_the_callers_to_choose(wired, api_client, months, expected):
    assert _pack(api_client, wired, HOUSE, months=months)["months"] == expected


def test_D3_a_month_this_report_cannot_read_is_refused_not_respelled(wired, api_client):
    """§CORE-66: a month name with no year was once a storable period. A gate that RESPELLS breaks
    its callers, so this one refuses and names what it was given."""
    r = _get(api_client, wired, HOUSE, ADMIN, period="october")
    assert r.status_code == 400
    assert "october" in r.json()["detail"].lower()


# ── §E the standard filters bind the READ ─────────────────────────────────────────────────────────
def test_E1_a_store_pick_narrows_the_pack(wired, api_client):
    one = _codes(HOUSE)[0]
    pack = _pack(api_client, wired, HOUSE, stores=one)
    labels = " ".join(str(r.get("label") or "") + str(r.get("store_code") or "")
                      for r in pack["stores"])
    for other in _codes(HOUSE)[1:]:
        assert other not in labels
    assert pack["scope_label"] == one


def test_E2_a_market_pick_narrows_the_pack_and_names_the_scope(wired, api_client):
    market = _first_market(HOUSE)
    other = _second_market(HOUSE)
    pack = _pack(api_client, wired, HOUSE, markets=market)
    assert pack["scope_label"] == market
    labels = " ".join(str(r.get("label") or "") + str(r.get("store_code") or "")
                      for r in pack["stores"])
    for code in OWN_MARKETS[HOUSE][other]:
        assert code not in labels, "a market pick must bind the read, not only the heading"


def test_E3_a_market_nobody_declared_yields_an_empty_pack_not_everything(wired, api_client):
    pack = _pack(api_client, wired, HOUSE, markets="Atlantis")
    assert pack["stores"] == []
    assert pack["scope_label"] == "Atlantis"


# ── §F the month in progress ──────────────────────────────────────────────────────────────────────
def test_F1_the_default_window_ends_at_the_month_that_CLOSED(wired, api_client):
    """FOUND IN THE FIRST LIVE RUN, 2026-12-07. With no `period` the pack ended at the month in
    progress, so seven days of December sat beside the whole of November and the headline announced
    revenue -83%. Every figure was right and the sentence was a lie. The default is now the last
    month that closed, decided in `month_review.default_period`."""
    from datetime import date
    r = api_client.get(PACK, params={"org_id": HOUSE}, headers=_as(wired, HOUSE, ADMIN))
    assert r.status_code == 200, r.text
    today = date.today()
    closed = f"{today.year - 1}-12" if today.month == 1 else f"{today.year}-{today.month - 1:02d}"
    body = r.json()
    assert body["months"][-1] == closed
    assert body["coverage"]["partial_months"] == [], "a closed month is never partial"


def test_F2_a_caller_who_asks_for_the_month_in_progress_is_told_which_one(wired, api_client):
    """Asking for it anyway is allowed — a manager mid-month wants the month so far. What is not
    allowed is letting it read as a fall, so the month is NAMED and the sentence travels into the
    PDF as well as onto the screen."""
    from datetime import date
    today = date.today()
    this_month = f"{today.year}-{today.month:02d}"
    body = _pack(api_client, wired, HOUSE, period=this_month)
    assert body["coverage"]["partial_months"] == [this_month]
    note = body["coverage"]["partial_note"] or ""
    assert "part" in note.lower() and "never as a fall" in note.lower(), note


# ── §G every figure names the rows behind it (§CORE-17) ───────────────────────────────────────────
def test_G1_each_months_total_opens_to_the_store_rows_behind_it(wired, api_client):
    """The drill-down coverage gate refuses a new report that summarises a figure with no way to the
    rows behind it. This asserts the panels arrive on the REAL payload, over the real reads — the
    pure proof (`harness_month_review.py` §H) cannot see whether the router attached them."""
    body = _pack(api_client, wired, HOUSE)
    drill = body.get("drilldown") or {}
    assert drill, "the payload carries no panels at all"
    month = body["months"][-1]
    panel = drill.get(f"month.{month}.revenue")
    assert panel, sorted(drill)[:8]
    assert panel["figure"]["unit"] == "money"
    assert len(panel["rows"]) == len(body["stores"])
    assert panel["tie_out"]["ties"] is True, panel["tie_out"].get("words")


def test_G2_every_row_names_a_relation_this_read_actually_came_out_of(wired, api_client):
    """A provenance claim nothing checked is the lie the mechanism exists to refuse, so the tables
    come from the sales read's OWN meta and not from a constant."""
    body = _pack(api_client, wired, HOUSE)
    month = body["months"][-1]
    panel = (body.get("drilldown") or {})[f"month.{month}.revenue"]
    named = {o.get("table") for r in panel["rows"] for o in (r.get("origins") or ())}
    assert named, "no row named any origin"
    assert named <= {"raw_sales", "daily_sales_feed", None}, named


def test_G3_the_four_PL_figures_are_refused_a_panel_and_the_refusal_is_written_down(wired,
                                                                                   api_client):
    """`profit_by_store` derives a whole statement per store, so the rows behind one net income are
    that statement's lines out of relations this pack never read. REPORTED, never papered over."""
    body = _pack(api_client, wired, HOUSE)
    drill, refused = body.get("drilldown") or {}, body.get("drilldown_refused") or {}
    month = body["months"][-1]
    for key in ("pl_revenue", "pl_gross_profit", "pl_opex", "pl_net_income"):
        assert f"month.{month}.{key}" not in drill, key
        assert "/accounts/pl" in (refused.get(key) or ""), key
    assert "revenue" not in refused, "a sales figure must not be refused"


@pytest.mark.parametrize("org,other", [(HOUSE, ORG_B), (ORG_B, ORG_C), (ORG_C, HOUSE)])
def test_G4_a_panel_discloses_only_what_the_report_already_showed(wired, api_client, org, other):
    """A drill-down is a second read of the same figure, so it is bound by the same tenant scope.
    The planted product word is checked in the PANEL rows specifically, because a panel is a second
    payload and a second payload is a second chance to leak."""
    body = _pack(api_client, wired, org)
    blob = json.dumps(body.get("drilldown") or {})
    assert OWN_WORD[other] not in blob, f"{other}'s words reached {org}'s panels"
    own = {r.get("label") for r in body["stores"]}
    for panel in (body.get("drilldown") or {}).values():
        for row in panel.get("rows") or ():
            assert row.get("label") in own, row.get("label")
