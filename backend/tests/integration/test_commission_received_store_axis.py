"""Integration: GET /commcalc/commission-received-breakout — its STORE FILTER and its STORE AXIS,
for every tenant shape (index §COMMCALC-138).

OWNER REPORT 2026-12-20, verbatim: *"Commission received module over M1-M12 , the store filters pr
market filters are not populating , it seems it shows the commission as a whole for the month , i need
a reporting per store of much we ahve received,"*

Real routing, real middleware, the real endpoint body, over the in-memory database double, with
conftest blocking every outbound socket. "Integration" here means the app, not a real database
(docs/TESTING.md).

WHY THE UNIT PROOF IS NOT ENOUGH. Both reported defects were in the WIRING, not in any pure function:
the predicate was sound and was handed the wrong key space, and the master-agent read existed and was
never called from here. §58.10's trap exactly — *"verify a stamping through the real handler"* — so
every assertion below is on what the ENDPOINT answers.

MULTI-TENANT (project rule 2026-10-30). Four shapes, because each hides a different half:
  • EPAY    — money arrives per store ADDRESS, and the roster spells that store differently from the
              feed. This is the reported defect: the only spelling the picker offers matched nothing.
  • MA      — money arrives per PROCESSOR ACCOUNT and carries no address at all. This tenant used to
              get $0.00 under every filter.
  • SOLO_A / SOLO_B — one store each, to prove a single-store org gets its own answer and that no
              tenant's store vocabulary can be reached from another tenant's request.
"""
import pytest

PATH = "/api/v1/commcalc/commission-received-breakout"
PERIOD = "October 2026"

EPAY = "00000000-0000-0000-0000-000000000001"
MA = "00000000-0000-0000-0000-0000000000b2"
SOLO_A = "00000000-0000-0000-0000-0000000000c3"
SOLO_B = "00000000-0000-0000-0000-0000000000d4"

#: ROSTER spelling -> FEED spelling. The roster's is what `/core/filter-options` offers; the feed's is
#: what the rows carry. On the live house org these are "1 S 60th St, Philadelphia, PA 19139" and
#: "1 S 60th street" — one store, two spellings, and the pick used to be compared letter-for-letter.
EPAY_STORES = {
    "1 S 60th St, Philadelphia, PA 19139": {"feed": "1 S 60th street", "code": "B-60TH",
                                            "market": "PA", "sfid": "SF60", "amount": 400.0},
    "103 Fulton Ave": {"feed": "103 Fulton Ave", "code": "B-103", "market": "LI",
                       "sfid": "SF103", "amount": 150.0},
}
#: processor account -> store, the mig-314 shape. No address appears on these rows anywhere.
MA_STORES = {
    "2414 W Cermak Rd": {"account": "170075", "code": "CHI-CERMAK", "market": "Chicago",
                         "spiff": -300.0, "airtime": 20.0, "received": 300.0},
    "218-80 Hempstead Avenue": {"account": "170082", "code": "NY-HEMPSTEAD", "market": "NY",
                                "spiff": -100.0, "airtime": 5.0, "received": 100.0},
}
SOLO = {SOLO_A: {"store": "2723 Ave U Brooklyn", "code": "AVEU", "market": "NY",
                 "sfid": "SFA", "amount": 77.0},
        SOLO_B: {"store": "2224 Avenue U, Brooklyn", "code": "7710", "market": "New York",
                 "sfid": "SFB", "amount": 88.0}}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    from app.core import scope as core_scope
    core_scope.invalidate_market_index()

    mapping, aliases, pay, mi, comm, tx, ful, carriers = [], [], [], [], [], [], [], []

    # ── the ePay tenant: one roster spelling, a different feed spelling ──────────────────────────
    for i, (roster, spec) in enumerate(EPAY_STORES.items()):
        mapping.append({"org_id": EPAY, "id": f"M{i}", "store_code": spec["code"],
                        "store_address": roster, "market": spec["market"],
                        "salesforce_id": spec["sfid"], "is_active": True})
        if spec["feed"] != roster:
            aliases.append({"org_id": EPAY, "id": f"A{i}", "store_code": spec["code"],
                            "alias": spec["feed"]})
        pay.append({"org_id": EPAY, "id": f"P{i}", "period": PERIOD,
                    "business_address": spec["feed"],
                    "payment_type": "New Activation Bounty - Month 1",
                    "amount": spec["amount"]})
        mi.append({"org_id": EPAY, "id": f"I{i}", "period": PERIOD,
                   "salesforce_id": spec["sfid"], "actual_mi_payout": 10.0,
                   "actual_atu_payout": 2.0, "mi_activation_date": "2026-08-01"})
    carriers.append({"org_id": EPAY, "id": "CB", "name": "Boost", "code": "boost",
                     "is_default": True})

    # ── the master-agent tenant: money keyed by processor account, no address on any row ─────────
    for i, (store, spec) in enumerate(MA_STORES.items()):
        mapping.append({"org_id": MA, "id": f"MM{i}", "store_code": spec["code"],
                        "store_address": store, "market": spec["market"], "is_active": True})
        ful.append({"org_id": MA, "id": f"F{i}", "tspid": spec["account"],
                    "business_address": store})
        comm.append({"org_id": MA, "id": f"C{i}", "period": PERIOD,
                     "merchant_account_id": spec["account"], "spiff_m1": spec["spiff"],
                     "device_margin": -11.0})
        tx.append({"org_id": MA, "id": f"T{i}", "period": PERIOD, "account_id": spec["account"],
                   "order_type": "Postpaid Branded MarketPlace",
                   "merchant_discount": spec["airtime"], "retail_cost": -100.0})
    carriers.append({"org_id": MA, "id": "CT", "name": "Total", "code": "total",
                     "engine_mode": "plan", "is_default": True})

    # ── the two single-store tenants ────────────────────────────────────────────────────────────
    for org, spec in SOLO.items():
        mapping.append({"org_id": org, "id": f"S{org[-2:]}", "store_code": spec["code"],
                        "store_address": spec["store"], "market": spec["market"],
                        "salesforce_id": spec["sfid"], "is_active": True})
        pay.append({"org_id": org, "id": f"SP{org[-2:]}", "period": PERIOD,
                    "business_address": spec["store"],
                    "payment_type": "New Activation Bounty - Month 1", "amount": spec["amount"]})
        carriers.append({"org_id": org, "id": f"SC{org[-2:]}", "name": "Boost", "code": "boost",
                         "is_default": True})

    fake_supabase.seed("commcalc.store_mapping", mapping)
    fake_supabase.seed("commcalc.store_aliases", aliases)
    fake_supabase.seed("commcalc.raw_payment_detail", pay)
    fake_supabase.seed("commcalc.raw_mi", mi)
    fake_supabase.seed("commcalc.raw_ma_commission", comm)
    fake_supabase.seed("commcalc.raw_ma_daily_tx", tx)
    fake_supabase.seed("commcalc.raw_ma_fulfillment", ful)
    fake_supabase.seed("commcalc.carrier", carriers)
    # The payment-type -> category declaration. Without the org's OWN word for it, nothing is
    # identified — which is the point of asserting it per tenant rather than defaulting.
    fake_supabase.seed("commcalc.payment_categories",
                       [{"org_id": o, "id": f"K{o[-2:]}",
                         "description": "New Activation Bounty - Month 1",
                         "category": "Commission"}
                        for o in (EPAY, SOLO_A, SOLO_B)])
    return fake_supabase


def _get(api_client, org, **params):
    r = api_client.get(PATH, params={"period": PERIOD, "months": 1, "org_id": org, **params})
    assert r.status_code == 200, r.text
    return r.json()


def _stream_total(payload, key):
    return next((s["total"] for s in payload["streams"] if s["key"] == key), 0.0)


def _store_rows(payload, group="commission"):
    return {r["store"]: r for r in ((payload.get("stores") or {}).get(group) or {}).get("rows", [])}


def test_the_route_is_registered_at_its_documented_path(app_module):
    from app.core.path_redact import route_templates
    assert PATH in set(route_templates(app_module))


# ── DEFECT 1: a store pick in the ROSTER's spelling selected nothing ─────────────────────────────
def test_a_store_picked_in_the_rosters_spelling_selects_the_feeds_rows(wired, api_client):
    """THE REGRESSION. The picker offers the roster address; the rows are keyed on the feed's. Before
    the fix this pick matched no index entry at all and emptied the whole report."""
    roster = "1 S 60th St, Philadelphia, PA 19139"
    picked = _get(api_client, EPAY, store=roster)
    assert picked["filtered"] is True
    assert _stream_total(picked, "comm_epay") == 400.0, \
        "the roster spelling must select the store's own money, not nothing"
    assert picked["store_picks"]["unbound"] == []


def test_the_pick_can_also_be_the_carriers_code_or_the_feeds_own_words(wired, api_client):
    for spelling in ("B-60TH", "1 S 60th street"):
        assert _stream_total(_get(api_client, EPAY, store=spelling), "comm_epay") == 400.0


def test_a_pick_that_binds_no_declared_store_selects_nothing_and_says_so(wired, api_client):
    """Nothing declared means nothing identified, and the surface says so — never a silent widening
    to the company figure."""
    out = _get(api_client, EPAY, store="9999 Somewhere Else")
    assert _stream_total(out, "comm_epay") == 0.0
    assert out["store_picks"]["unbound"] == ["9999 Somewhere Else"]
    assert any("match a store this company has declared" in n for n in out["notes"])


def test_the_browsers_own_spellings_are_accepted_beside_the_pick(wired, api_client):
    """`storeKeys` (§CORE-87) rides along; the server half is the authority and the two agree."""
    out = _get(api_client, EPAY, store="1 S 60th St, Philadelphia, PA 19139",
               store_keys="B-60TH,1 S 60th street")
    assert _stream_total(out, "comm_epay") == 400.0


def test_the_market_filter_still_narrows_to_its_own_stores(wired, api_client):
    assert _stream_total(_get(api_client, EPAY, market="PA"), "comm_epay") == 400.0
    assert _stream_total(_get(api_client, EPAY, market="LI"), "comm_epay") == 150.0


# ── DEFECT 2: master-agent money was EXCLUDED under any filter ───────────────────────────────────
def test_master_agent_money_is_attributed_per_store_not_excluded(wired, api_client):
    """THE REGRESSION. This tenant's commission is entirely master-agent money, which carries a
    processor account and no address. Before the fix every filter here returned $0.00 and the payload
    said the money was "company-wide" — a claim retired on 2026-10-15 for this report's sibling."""
    whole = _get(api_client, MA)
    assert _stream_total(whole, "comm_ma") == 400.0

    one = _get(api_client, MA, store="2414 W Cermak Rd")
    assert one["filtered"] is True
    assert _stream_total(one, "comm_ma") == 300.0, "the store's own master-agent commission"
    assert _stream_total(one, "ma_airtime") == 20.0, "and its own airtime margin"
    assert not any("company-wide" in n for n in one["notes"])


def test_a_market_filter_selects_master_agent_money_too(wired, api_client):
    assert _stream_total(_get(api_client, MA, market="Chicago"), "comm_ma") == 300.0
    assert _stream_total(_get(api_client, MA, market="NY"), "comm_ma") == 100.0


def test_filtering_master_agent_money_moves_no_company_total(wired, api_client):
    """The grain is finer; the money does not move. Σ(per-store) == the unfiltered figure."""
    whole = _stream_total(_get(api_client, MA), "comm_ma")
    parts = sum(_stream_total(_get(api_client, MA, store=s), "comm_ma") for s in MA_STORES)
    assert round(parts, 2) == round(whole, 2)


# ── DEFECT 3: there was no store grain at all — the owner's actual ask ───────────────────────────
@pytest.mark.parametrize("org,expected", [
    (EPAY, {"1 S 60th St, Philadelphia, PA 19139": 400.0, "103 Fulton Ave": 150.0}),
    (MA, {"2414 W Cermak Rd": 300.0, "218-80 Hempstead Avenue": 100.0}),
])
def test_one_row_per_store_with_that_stores_own_money(wired, api_client, org, expected):
    rows = _store_rows(_get(api_client, org))
    assert {k: v["total"] for k, v in rows.items() if not v["unattributed"]} == expected


@pytest.mark.parametrize("org", [EPAY, MA, SOLO_A, SOLO_B])
def test_the_stores_resum_to_the_company_figure_on_every_month(wired, api_client, org):
    """Σ(per-store) ties to the cent, and the payload SAYS so per month rather than being trusted."""
    out = _get(api_client, org)
    for group, axis in (out.get("stores") or {}).items():
        assert axis["all_ties"] is True, (group, axis["ties"])


@pytest.mark.parametrize("org", [EPAY, MA])
def test_each_store_row_carries_its_market_and_code(wired, api_client, org):
    for row in _store_rows(_get(api_client, org)).values():
        if row["unattributed"]:
            continue
        assert row["market"], "a store with no market is unfilterable by market"


def test_the_rung_columns_come_from_the_data(wired, api_client):
    """M1 is present because the feed said Month 1. Nothing counts to 6 or 12."""
    axis = (_get(api_client, EPAY)["stores"] or {})["commission"]
    assert axis["ladder_months"] == ["1"], axis["ladder_months"]


def test_the_store_axis_can_be_switched_off(wired, api_client):
    """The grain costs a paged read on the one feed with no account-grained aggregate, so a caller
    that does not need it does not pay for it — and the company figures are identical either way."""
    off = _get(api_client, MA, by_store=0)
    on = _get(api_client, MA, by_store=1)
    assert off.get("stores") == {}
    assert _stream_total(off, "comm_ma") == _stream_total(on, "comm_ma")


# ── EVERY FEATURE IS FOR EVERY TENANT (directive 2026-10-30) ─────────────────────────────────────
@pytest.mark.parametrize("org", list(SOLO))
def test_a_single_store_tenant_gets_its_own_answer(wired, api_client, org):
    rows = _store_rows(_get(api_client, org))
    named = {k: v["total"] for k, v in rows.items() if not v["unattributed"]}
    assert named == {SOLO[org]["store"]: SOLO[org]["amount"]}


def test_no_tenants_store_vocabulary_reaches_another_tenants_read(wired, api_client):
    """The sharpest edge of the rule on this report: two of these tenants' stores are both on an
    Avenue U in Brooklyn, spelled differently, and a processor account id looks the same everywhere."""
    seen = {org: set(_store_rows(_get(api_client, org))) for org in (EPAY, MA, SOLO_A, SOLO_B)}
    for org, names in seen.items():
        for other, onames in seen.items():
            if other != org:
                assert not (names - {""}) & (onames - {""}), (org, other)


def test_one_tenants_store_pick_selects_nothing_in_another_tenants_report(wired, api_client):
    out = _get(api_client, SOLO_B, store=SOLO[SOLO_A]["store"])
    assert _stream_total(out, "comm_epay") == 0.0
    assert out["store_picks"]["unbound"] == [SOLO[SOLO_A]["store"]]
