"""Integration: GET /commcalc/tile-layout for the Sales & Performance hub, for EVERY tenant.

WHY THIS TEST EXISTS (index §CORE-98, owner directive 2026-12-17: *"move sales and performance to its
own tab on the side bar out of the icnentives"*).

"Sales & Performance" used to be a master TILE inside the Incentives dashboard's designed layout
(mig 947). The pages now form their own `rbac.NAV` group, and mig 1169 makes the STORED layouts
follow that declaration: the Incentives layout drops the tile, and the new group's hub gets a house
layout of its own. The declaration lives in the browser bundle and is unit-proved beside it
(`frontend/src/lib/__tests__/sales-performance-group.test.ts`); what this test presses is the API
half — real routing, real middleware, the real endpoint, over the in-memory database double with
conftest blocking every outbound socket (docs/TESTING.md: there is no staging Supabase).

WHAT IT PINS, and why each one would otherwise be a silent regression:

  · THE NEW HUB RESOLVES A LAYOUT. `/hub/sales-performance` reads `?module=sales-performance`. If
    the seeded key and the slug ever disagree the dashboard still renders — from the auto-derived
    default — so nothing would look broken while the designed arrangement was simply never served.
  · ONE PAGE, ONE DASHBOARD. No href named by the new layout may still be named by the Incentives
    layout: two dashboards offering the same page is the duplicate-door defect the move was for.
  · MULTI-TENANT (project rule 2026-10-30). Every assertion runs for THREE orgs. The house row is
    the platform default every tenant inherits (`resolved_from == 'house'`), and a tenant that
    designs its own gets ITS row and never another tenant's — a leak surfaces as the wrong tenant's
    words rather than as a number that is hard to argue about.
"""
import json
import os
import re

import pytest

ENDPOINT = "/api/v1/commcalc/tile-layout"
HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "00000000-0000-0000-0000-0000000000b2"
ORG_C = "00000000-0000-0000-0000-0000000000b3"
TENANTS = [HOUSE, ORG_B, ORG_C]

SLUG = "sales-performance"          # tile-hubs.slugGroup('Sales & Performance')
INCENTIVES = "incentives"

#: THE SUBJECTS ARE READ FROM THE DECLARATIONS, NEVER RETYPED. A test that spells the pages itself
#: can only agree with whatever it was written beside; these three readers make the test fail when
#: rbac.ts or mig 1169 stops saying what this file claims they say.
ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def _nav_group_hrefs(group):
    """The hrefs rbac.NAV declares for one group (the hub entry excluded)."""
    block = _read("frontend/src/lib/rbac.ts").split("export const NAV: NavGroup[] = [", 1)[1]
    part = re.split(r"\n  \{ group: '", block)
    body = next(p for p in part[1:] if p.split("'", 1)[0] == group).split("\n  ]},", 1)[0]
    return [h for h in re.findall(r"href: '([^']+)'", body) if not h.startswith("/hub/")]


def _seeded_layout(migration, key):
    """The tile layout a migration INSERTs for one `tiles` key, parsed back out of its SQL."""
    sql = _read(f"database/migrations/{migration}")
    raw = sql.split(f"'tiles', '{key}', '", 1)[1].split("')\nON CONFLICT", 1)[0]
    return json.loads(raw)


def _trimmed_incentives():
    """What mig 1169's UPDATE leaves of the mig-947 Incentives layout: every tile but the moved one."""
    lay = _seeded_layout("947_commission_discrepancy_hub.sql", "incentives")
    lay["tiles"] = [t for t in lay["tiles"] if t.get("title") != "Sales & Performance"]
    return lay


#: The pages the new group declares — what its dashboard must offer.
MOVED = _nav_group_hrefs("Sales & Performance")
#: The house layout mig 1169 seeds for the new hub, and what mig 1169 leaves of the Incentives one.
HOUSE_SALES_LAYOUT = _seeded_layout("1169_sales_performance_group.sql", SLUG)
HOUSE_INCENTIVES_LAYOUT = _trimmed_incentives()

#: A tenant's OWN design for the same hub, spelled so a leak is unmistakable.
ORG_B_OWN_LAYOUT = {"version": 1, "tiles": [
    {"title": "Nassau sales only", "icon": "📍", "items": [{"href": "/commcalc/sales-report"}]},
]}


def _row(org, key, layout):
    return {"org_id": org, "scope": "tiles", "key": key, "label": json.dumps(layout)}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """The two house layouts mig 1169 leaves behind, plus one tenant's own design for the new hub."""
    for mod in ("app.modules.commcalc.router.get_supabase", "app.modules.commcalc.router.sb"):
        monkeypatch.setattr(mod, lambda: fake_supabase, raising=False)
    # ONE seed call: `seed` replaces a relation, so a per-tenant call in a loop would leave only the
    # last org's rows and make a leak test pass by accident.
    fake_supabase.seed("commcalc.ui_label_override", [
        _row(HOUSE, SLUG, HOUSE_SALES_LAYOUT),
        _row(HOUSE, INCENTIVES, HOUSE_INCENTIVES_LAYOUT),
        _row(ORG_B, SLUG, ORG_B_OWN_LAYOUT),
    ])
    return fake_supabase


def _get(api_client, org, module):
    r = api_client.get(ENDPOINT, params={"module": module, "org_id": org})
    assert r.status_code == 200, r.text
    return r.json()


def _hrefs(layout):
    return [i["href"] for t in (layout or {}).get("tiles", []) for i in t.get("items", [])]


@pytest.mark.parametrize("org", [HOUSE, ORG_C])
def test_the_new_hub_serves_the_house_layout_to_every_tenant_that_designed_none(wired, api_client, org):
    body = _get(api_client, org, SLUG)
    assert body["module"] == SLUG
    assert body["resolved_from"] == "house", "the platform default is what a tenant inherits"
    assert [t["title"] for t in body["layout"]["tiles"]] == \
        [t["title"] for t in HOUSE_SALES_LAYOUT["tiles"]]
    assert sorted(_hrefs(body["layout"])) == sorted(MOVED), "every moved page has a door here"


def test_a_tenant_that_designed_its_own_gets_its_own_and_only_its_own(wired, api_client):
    mine = _get(api_client, ORG_B, SLUG)
    assert mine["resolved_from"] == "tenant"
    assert [t["title"] for t in mine["layout"]["tiles"]] == ["Nassau sales only"]
    for other in (HOUSE, ORG_C):
        body = _get(api_client, other, SLUG)
        assert "Nassau sales only" not in [t["title"] for t in body["layout"]["tiles"]], \
            f"{ORG_B}'s own design reached {other}"


@pytest.mark.parametrize("org", TENANTS)
def test_one_page_one_dashboard_incentives_no_longer_offers_the_sales_pages(wired, api_client, org):
    inc = _get(api_client, org, INCENTIVES)
    offered = set(_hrefs(inc["layout"]))
    assert offered, "the Incentives dashboard still has its own tiles"
    assert not offered & set(MOVED), sorted(offered & set(MOVED))
    assert "Sales & Performance" not in [t["title"] for t in inc["layout"]["tiles"]]
