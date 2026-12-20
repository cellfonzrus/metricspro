"""Integration: GET /commcalc/carrier-vs-pay/{period} — its STORE filter, in the key space the rows
actually live in (index §COMMCALC-138).

THE SIBLING §COMMCALC-138 NAMED AND DID NOT TOUCH. That change fixed the Commission Received
breakout and reported, in writing, that this endpoint kept a private letter-for-letter store fold
(`(r['store'] or '').lower() in picks` over its own `.split(',')`) — "named here for its own change
rather than altered unmeasured". This is that change, and the measurement it waited for was taken
live on 2026-12-20, November 2026, through this same handler:

  • house org   — 31 picker options, 25 distinct row stores, **3** reachable by the old rule, **24**
                  through canonical identity. Unreachable included '1 S 60th street',
                  '5135 BERGENLINE', '4712 White Plains Rd', '509 Nostrand Ave' and 18 more.
  • LuxeLink    — 22 picker options, 17 distinct row stores, **4** reachable, **17** through identity
                  ('4640-A W Diversey Ave', '3352 W 26th St', '2414 W Cermak Rd' and 10 more).

So the store filter on a MONEY report answered for about one store in eight, silently: the picker
offers the ROSTER spelling, `rep_commissions.store` carries the FEED's, and an empty table under a
store's own name reads as "this store's reps earned nothing".

WHY AN ENDPOINT TEST AND NOT ONLY A HARNESS. Both halves of this defect were WIRING: the predicate
(`_leg_passes`) was already sound and was handed the wrong key space (§58.10 — verify a stamping
through the real handler). The permission gate is satisfied here rather than skipped, because the
gate is what blocked the first attempt to measure it.

MULTI-TENANT (directive 2026-10-30) — four orgs, each a different shape:
  • ROSTER_FEED  — roster and feed spell the store differently (the reported defect).
  • CODE_ONLY    — the picker's option is the store CODE; the rows carry an address.
  • SOLO_LOWER   — one store, the feed shouting it in a different case.
  • SOLO_COMMA   — one store whose declared spelling CONTAINS COMMAS, which the wire format splits.
"""
import pytest

PATH = "/api/v1/commcalc/carrier-vs-pay/November 2026"
PERIOD = "November 2026"

ROSTER_FEED = "00000000-0000-0000-0000-000000000001"
CODE_ONLY = "00000000-0000-0000-0000-0000000000b2"
SOLO_LOWER = "00000000-0000-0000-0000-0000000000c3"
SOLO_COMMA = "00000000-0000-0000-0000-0000000000d4"

#: roster spelling (what `/core/filter-options` offers) -> the FEED's spelling (what the rows carry).
#: The live house shape, measured 2026-12-20.
STORES = {
    ROSTER_FEED: [
        {"roster": "1 S 60th St, Philadelphia, PA 19139", "feed": "1 S 60th street",
         "code": "B-60TH", "market": "PA", "rep": "ALPHA ONE", "paid": 400.0},
        {"roster": "103 Fulton Ave", "feed": "103 Fulton Ave", "code": "B-103",
         "market": "LI", "rep": "BETA TWO", "paid": 150.0},
    ],
    CODE_ONLY: [
        {"roster": "2414 W Cermak Rd", "feed": "2414 w cermak rd", "code": "CHI-CERMAK",
         "market": "Chicago", "rep": "GAMMA THREE", "paid": 220.0},
        {"roster": "218-80 Hempstead Avenue", "feed": "218-80 Hempstead Ave",
         "code": "NY-HEMPSTEAD", "market": "NY", "rep": "DELTA FOUR", "paid": 90.0},
    ],
    SOLO_LOWER: [
        {"roster": "2723 Ave U Brooklyn", "feed": "2723 AVE U BROOKLYN", "code": "AVEU",
         "market": "NY", "rep": "EPSILON FIVE", "paid": 77.0},
    ],
    SOLO_COMMA: [
        {"roster": "2224 Avenue U, Brooklyn, NY 11229", "feed": "2224 Avenue U",
         "code": "7710", "market": "New York", "rep": "ZETA SIX", "paid": 88.0},
    ],
}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    from app.core import scope as core_scope
    core_scope.invalidate_market_index()

    mapping, aliases, pay, carriers, roster = [], [], [], [], []
    for org, specs in STORES.items():
        for i, s in enumerate(specs):
            mapping.append({"org_id": org, "id": f"M{org[-2:]}{i}", "store_code": s["code"],
                            "store_address": s["roster"], "market": s["market"],
                            "is_active": True})
            roster.append({"org_id": org, "id": f"R{org[-2:]}{i}", "store_code": s["code"],
                           "address": s["roster"], "market": s["market"], "is_active": True})
            if s["feed"] != s["roster"]:
                aliases.append({"org_id": org, "id": f"A{org[-2:]}{i}",
                                "store_code": s["code"], "alias": s["feed"]})
            # The EMPLOYEE side, as stored: the rep's store is the FEED's spelling.
            pay.append({"org_id": org, "id": f"P{org[-2:]}{i}", "period": PERIOD,
                        "epay_salesperson": s["rep"], "store": s["feed"],
                        "total_commission": s["paid"], "boost_commission": s["paid"]})
        carriers.append({"org_id": org, "id": f"C{org[-2:]}", "name": "Boost", "code": "boost",
                         "is_default": True})

    fake_supabase.seed("commcalc.store_mapping", mapping)
    fake_supabase.seed("commcalc.store_aliases", aliases)
    fake_supabase.seed("storeops.stores", roster)
    fake_supabase.seed("commcalc.rep_commissions", pay)
    fake_supabase.seed("commcalc.carrier", carriers)
    return fake_supabase


def _get(api_client, org, expect=200, **params):
    r = api_client.get(PATH, params={"org_id": org, **params})
    assert r.status_code == expect, r.text
    return r.json()


def _reps(payload):
    return {str(r.get("rep") or "").upper() for r in payload["rows"]}


def test_the_route_is_registered_at_its_documented_path(app_module):
    from app.core.path_redact import route_templates
    assert "/api/v1/commcalc/carrier-vs-pay/{period}" in set(route_templates(app_module))


# ── THE DEFECT: the only spelling the picker offers selected nothing ─────────────────────────────
def test_a_store_picked_in_the_rosters_spelling_selects_the_feeds_rows(wired, api_client):
    """THE REGRESSION. Measured live: 3 of 25 house stores were reachable this way. The pick is the
    roster's address and the row carries the feed's — one store, two spellings."""
    out = _get(api_client, ROSTER_FEED, store="1 S 60th St, Philadelphia, PA 19139")
    assert _reps(out) == {"ALPHA ONE"}, \
        "the roster spelling must select that store's reps, not none of them"
    assert out["store_picks"]["unbound"] == []
    assert out["meta"]["filtered"]["reps_shown"] == 1


@pytest.mark.parametrize("spelling", ["1 S 60th street", "B-60TH",
                                      "1 S 60th St, Philadelphia, PA 19139"])
def test_every_declared_spelling_of_one_store_is_one_store(wired, api_client, spelling):
    assert _reps(_get(api_client, ROSTER_FEED, store=spelling)) == {"ALPHA ONE"}


def test_a_pick_whose_own_spelling_contains_commas_is_not_split_into_fragments(wired, api_client):
    """The wire format is a comma list and a postal address contains commas. `parse_picks`'s
    whole-value-first rule is dereferenced here, not re-implemented — a local `.split(',')` turns
    this pick into three fragments, none of which is a store."""
    out = _get(api_client, SOLO_COMMA, store="2224 Avenue U, Brooklyn, NY 11229")
    assert _reps(out) == {"ZETA SIX"}
    assert out["store_picks"]["basis"] == ["whole_value"]


def test_several_stores_can_still_be_picked_as_a_comma_list(wired, api_client):
    out = _get(api_client, ROSTER_FEED, store="1 S 60th street,103 Fulton Ave")
    assert _reps(out) == {"ALPHA ONE", "BETA TWO"}
    assert out["store_picks"]["basis"] == ["comma_separated"]


def test_a_pick_that_binds_no_declared_store_selects_nothing_and_says_so(wired, api_client):
    """Nothing declared means nothing identified, and the surface SAYS so — a store filter that
    silently selects no rows is indistinguishable from a store that earned nothing."""
    out = _get(api_client, ROSTER_FEED, store="9999 Somewhere Else")
    assert out["rows"] == []
    assert out["store_picks"]["unbound"] == ["9999 Somewhere Else"]
    assert "did not match a store this company has declared" in out["meta"]["filter_note"]


def test_an_unfiltered_read_is_unchanged_and_names_no_pick(wired, api_client):
    out = _get(api_client, ROSTER_FEED)
    assert _reps(out) == {"ALPHA ONE", "BETA TWO"}
    assert out["store_picks"] == {"keys": [], "bound": [], "unbound": [], "basis": [],
                                  "picked": ""}
    assert "filtered" not in out["meta"]


# ── THE MARKET HALF: measured sound, and routed through the same predicate ───────────────────────
def test_the_market_filter_still_narrows_to_its_own_stores(wired, api_client):
    assert _reps(_get(api_client, ROSTER_FEED, market="PA")) == {"ALPHA ONE"}
    assert _reps(_get(api_client, ROSTER_FEED, market="LI")) == {"BETA TWO"}


def test_a_market_and_a_store_pick_intersect_never_widen(wired, api_client):
    assert _reps(_get(api_client, ROSTER_FEED, market="PA", store="103 Fulton Ave")) == set()
    assert _reps(_get(api_client, ROSTER_FEED, market="LI", store="103 Fulton Ave")) == {"BETA TWO"}


def test_the_company_tiles_are_not_narrowed_by_a_pick(wired, api_client):
    """§CORE-17.3k, unchanged by this change and asserted so it cannot drift: the strip is folded
    over the whole month while the table is narrowed."""
    whole, one = _get(api_client, ROSTER_FEED), _get(api_client, ROSTER_FEED, store="B-60TH")
    assert one["totals"] == whole["totals"]


# ── EVERY FEATURE IS FOR EVERY TENANT (directive 2026-10-30) ─────────────────────────────────────
@pytest.mark.parametrize("org", list(STORES))
def test_every_declared_store_of_every_tenant_is_reachable_by_its_own_roster_spelling(
        wired, api_client, org):
    """THE MEASUREMENT, as an assertion: every store the picker offers selects its own rows, for
    every tenant shape — not 3 of 25."""
    for s in STORES[org]:
        out = _get(api_client, org, store=s["roster"])
        assert _reps(out) == {s["rep"]}, (org, s["roster"])
        assert out["store_picks"]["unbound"] == []


@pytest.mark.parametrize("org", list(STORES))
def test_every_store_is_also_reachable_by_the_code_the_picker_offers_beside_it(
        wired, api_client, org):
    for s in STORES[org]:
        assert _reps(_get(api_client, org, store=s["code"])) == {s["rep"]}, (org, s["code"])


def test_one_tenants_store_pick_selects_nothing_in_another_tenants_report(wired, api_client):
    """A tenant's vocabulary never reaches another tenant's read: both single-store orgs sit on an
    Avenue U in Brooklyn, spelled differently."""
    out = _get(api_client, SOLO_COMMA, store=STORES[SOLO_LOWER][0]["roster"])
    assert out["rows"] == []
    assert out["store_picks"]["bound"] == []


def test_the_sum_over_every_store_pick_is_the_unfiltered_population(wired, api_client):
    """The filter narrows; it never loses or duplicates a rep."""
    for org, specs in STORES.items():
        seen = set()
        for s in specs:
            seen |= _reps(_get(api_client, org, store=s["roster"]))
        assert seen == _reps(_get(api_client, org)), org


# ── THE GATE IS SATISFIED, NOT SKIPPED ───────────────────────────────────────────────────────────
def test_the_carrier_permission_still_gates_this_surface(wired, api_client, monkeypatch):
    """The whole report is manager-only (§6m). The filter tests above run with the gate SATISFIED;
    this one proves the gate is still there and still refuses."""
    monkeypatch.setattr("app.modules.commcalc.router._can_view_carrier_commission",
                        lambda *a, **k: False)
    _get(api_client, ROSTER_FEED, expect=403)
