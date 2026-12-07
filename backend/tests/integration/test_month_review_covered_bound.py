"""SECURITY PASS (2026-12-07) — THE MARKET BOUND on the Month Review, as a regression.

THE FINDING. The Weekly Performance Review passes the request's `markets` and the caller's own
bound as TWO arguments (`markets=markets, only_markets=covered`) and INTERSECTS them, so a filter
can only narrow an assignment. PR #832 copied that gate and collapsed the two:

    eff_markets = markets or (",".join(sorted(covered)) if covered else "")

— the caller's own `markets=` REPLACED their assignment. A manager bounded to one market typed
another market's name into the URL and was served it: in the JSON, in the scope label the document
prints, and inside the PDF, where nothing downstream reads to notice. The second half of the same
finding: the P&L branch rebuilt its row list from the ORG-WIDE statement whenever a market was
picked, discarding the RBAC store keyset with it, so a manager bounded to two of a market's five
stores was handed all five.

THE CLASS, for the next report: a BOUND and a FILTER are two different facts, and a route that
collapses them into one argument lets the filter stand in for the bound. The intersection now has
ONE home — `app.core.scope.bounded_markets` — proven in `harness_core_scope.py` §M and locked onto
both routes by `harness_month_review.py` §I.

These tests are the END-TO-END witness: a real covered manager, a real market pick, against books
that really do hold the other market's stores. A bound checked where the data is absent is no bound
at all, which is the 2026-11-30 lesson in this very gate.

    python3 -m pytest tests/integration/test_month_review_covered_bound.py -q
"""
import re
import zlib

import pytest

from .test_month_review_endpoint import (  # noqa: F401  — reuse the pack's own fixtures
    PACK, PDF, HOUSE, ORG_B, TENANTS, PERIOD, OWN_MARKETS, _roles, _app_users,
    wired, _as)

REGIONAL = "regional_manager"


@pytest.fixture
def covered(wired, monkeypatch):
    """A manager at market scope, ASSIGNED to the tenant's FIRST market and no other."""
    rows = [{"id": f"r{i}reg", "org_id": org, "name": REGIONAL,
             "permissions": {"scope": "market", "modules": ["commissions"]}}
            for i, org in enumerate(TENANTS)]
    wired.seed("storeops.roles", _roles() + rows)
    wired.seed("storeops.app_users", _app_users() + [
        {"id": f"u{i}{REGIONAL}", "org_id": org, "auth_id": f"{i}-{REGIONAL}",
         "employee_id": f"E{i}{REGIONAL}", "role": REGIONAL, "is_active": True,
         "full_name": "regional", "email": f"{i}reg@example.com"}
        for i, org in enumerate(TENANTS)])

    def _span(params):
        org = str((params or {}).get("p_org_id") or "")
        eid = str((params or {}).get("p_employee_id") or "")
        if org not in TENANTS or eid != f"E{TENANTS.index(org)}{REGIONAL}":
            return []
        first = sorted(OWN_MARKETS[org])[0]
        return [{"store_code": c} for c in OWN_MARKETS[org][first]]
    wired.seed_rpc("org_span_for_manager", _span)

    # THE BOOKS. `statement_engine.profit_by_store` is ORG-scoped: in production it answers with
    # every store of the tenant and the route is what must bound it. Modelled here so the bound is
    # measured against data that really is there.
    from app.modules.account import statement_engine as _stmt

    def _pbs(client, org_id, period):
        return {"period": period,
                "stores": [{"store": code, "store_code": code, "market": market,
                            "revenue": 1000.0, "cogs": 400.0, "operating_cost": 300.0,
                            "gross_profit": 600.0, "net_income": 300.0}
                           for market, codes in OWN_MARKETS[org_id].items() for code in codes]}
    monkeypatch.setattr(_stmt, "profit_by_store", _pbs, raising=False)
    return wired


# ── the PRODUCTION shape: `storeops.app_config.rbac_enabled` is TRUE on the live database, so a
# covered caller's RBAC keyset really is applied to the sales half too.
@pytest.fixture
def covered_rbac(covered):
    covered.seed("storeops.app_config", [{"id": 1, "org_id": HOUSE, "rbac_enabled": True}])
    return covered


def _get(api_client, w, org, path=PACK, **params):
    return api_client.get(path, params={"org_id": org, "period": PERIOD, **params},
                          headers=_as(w, org, REGIONAL))


def _mine_and_other(org):
    ms = sorted(OWN_MARKETS[org])
    return ms[0], ms[1]


def _rows_of(pack):
    """Every store row the pack prints, as (store key, market) — whatever the key is spelled."""
    return [(str(s.get("store_key") or s.get("store_code") or s.get("label") or ""),
             str(s.get("market") or "")) for s in (pack.get("stores") or [])]


def _foreign(pack, org, other):
    """Anything in the pack that belongs to a market this caller does not manage."""
    codes = {str(c) for c in OWN_MARKETS[org][other]}
    bad = [(k, m) for k, m in _rows_of(pack) if k in codes or m == other]
    if other in str(pack.get("scope_label") or ""):
        bad.append(("scope_label", pack.get("scope_label")))
    if other in str(((pack.get("params") or {}).get("markets")) or ""):
        bad.append(("params.markets", (pack.get("params") or {}).get("markets")))
    return bad


@pytest.mark.parametrize("org", [HOUSE, ORG_B])
def test_the_bounded_manager_opens_their_own_market(covered, api_client, org):
    """CONTROL — the bound does not break the report it bounds."""
    mine, other = _mine_and_other(org)
    r = _get(api_client, covered, org, months=1)
    assert r.status_code == 200, r.text[:300]
    pack = r.json()
    assert _rows_of(pack), "a bounded manager must still get their own market's rows"
    assert not _foreign(pack, org, other), _foreign(pack, org, other)
    assert mine in str(pack.get("scope_label")), pack.get("scope_label")


@pytest.mark.parametrize("org", [HOUSE, ORG_B])
def test_a_market_they_do_not_manage_is_refused_even_when_they_ask_for_it(covered, api_client,
                                                                         org):
    """THE DEFECT. `markets=<not mine>` must NOT widen the bound — not in the rows, not in the
    scope label, not in the `params` echo."""
    _mine, other = _mine_and_other(org)
    r = _get(api_client, covered, org, months=1, markets=other)
    assert r.status_code == 200, r.text[:300]
    assert not _foreign(r.json(), org, other), _foreign(r.json(), org, other)


@pytest.mark.parametrize("org", [HOUSE, ORG_B])
def test_the_pdf_bytes_carry_no_market_they_do_not_manage(covered, api_client, org):
    """WHERE IT REACHES FURTHEST. A pack that is bytes is read by nobody downstream, so the bound
    has to hold at the renderer. The PDF's own streams are decompressed and searched."""
    _mine, other = _mine_and_other(org)
    r = _get(api_client, covered, org, path=PDF, months=1, markets=other)
    assert r.status_code == 200, r.text[:300]
    blob = r.content
    chunks = [blob.decode("latin-1")]
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", blob, re.S):
        try:
            chunks.append(zlib.decompress(m.group(1)).decode("latin-1"))
        except Exception:
            pass
    joined = " ".join(chunks)
    hits = [c for c in OWN_MARKETS[org][other] if c in joined] + ([other] * (other in joined))
    assert not hits, f"the PDF carries {hits} for a manager assigned only to {_mine}"


@pytest.mark.parametrize("org", [HOUSE, ORG_B])
def test_with_the_keyset_in_force_the_market_pick_reaches_nothing_foreign(covered_rbac,
                                                                         api_client, org):
    """The live shape, with `rbac_enabled` on — including the P&L half, which used to rebuild its
    rows from the org-wide statement and drop the keyset. `pl_*` on a foreign row is that leak."""
    _mine, other = _mine_and_other(org)
    r = _get(api_client, covered_rbac, org, months=1, markets=other)
    assert r.status_code == 200, r.text[:300]
    pack = r.json()
    assert not _foreign(pack, org, other), _foreign(pack, org, other)
    # and no drill-down panel may name a foreign store either: a panel is a second door onto rows.
    codes = {str(c) for c in OWN_MARKETS[org][other]}
    for key, panel in (pack.get("drilldown") or {}).items():
        named = {str(rr.get("label") or rr.get("store") or "") for rr in (panel.get("rows") or [])}
        assert not (named & codes), f"panel {key} names {sorted(named & codes)}"


@pytest.mark.parametrize("org", [HOUSE, ORG_B])
def test_a_comma_list_mixing_one_they_manage_with_one_they_do_not(covered_rbac, api_client, org):
    """A pick is an intersection, not a union: the market they hold is served, the other is not."""
    mine, other = _mine_and_other(org)
    r = _get(api_client, covered_rbac, org, months=1, markets=f"{mine},{other}")
    assert r.status_code == 200, r.text[:300]
    pack = r.json()
    assert not _foreign(pack, org, other), _foreign(pack, org, other)
    assert _rows_of(pack), "the market they DO manage must still be served"


@pytest.mark.parametrize("org", [HOUSE, ORG_B])
def test_an_unknown_market_is_an_empty_pack_never_the_whole_company(covered_rbac, api_client, org):
    """THE TRUTHINESS HALF of the finding. An empty intersection is falsy, and a caller that reads
    `if markets:` serves everything. An empty bound must produce an EMPTY report."""
    r = _get(api_client, covered_rbac, org, months=1, markets="NoSuchMarket")
    assert r.status_code == 200, r.text[:300]
    pack = r.json()
    assert _rows_of(pack) == [], _rows_of(pack)
    assert "All stores" not in str(pack.get("scope_label")), pack.get("scope_label")


def test_the_covered_manager_cannot_name_another_tenants_org(covered_rbac, api_client):
    r = api_client.get(PACK, params={"org_id": ORG_B, "period": PERIOD, "months": 1},
                       headers=_as(covered_rbac, HOUSE, REGIONAL))
    assert r.status_code in (401, 403), r.text[:300]


def test_a_malformed_request_is_a_stated_refusal_never_a_500(covered_rbac, api_client):
    for bad in ("october", "../..", "2026-13", "%2e%2e"):
        r = api_client.get(PACK, params={"org_id": HOUSE, "period": bad},
                           headers=_as(covered_rbac, HOUSE, REGIONAL))
        assert r.status_code != 500, (bad, r.text[:200])
    for bad in (0, 9999, -3):
        r = api_client.get(PACK, params={"org_id": HOUSE, "period": PERIOD, "months": bad},
                           headers=_as(covered_rbac, HOUSE, REGIONAL))
        assert r.status_code != 500, (bad, r.text[:200])
    r = api_client.get(PACK, params={"org_id": "not-a-uuid", "period": PERIOD},
                       headers=_as(covered_rbac, HOUSE, REGIONAL))
    assert r.status_code != 500, r.text[:200]
