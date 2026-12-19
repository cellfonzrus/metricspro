"""INTEGRATION: every filter OPTION list is bounded by the same bound as the rows — §CORE-103.

OWNER REPORT 2026-12-19: *"The sales rep on boost are able to see correct action plans and daily
goals I checked suanny and Soumya they were able tonsee all stores and not there targets or action
plan, check and fix"*.

Measured on production that day: a self-scoped Boost rep's ROWS were narrowed to the stores their
December shifts and punches place them at (5 for one rep, 1 for the other) while the STORE and MARKET
pickers beside those rows offered all 29 house stores and all 4 markets.

`GET /core/filter-options` is the option SOURCE behind every adopter of the shared filter bar, so it
is also the security boundary: whatever the browser is handed is what a pick can narrow to.
§CORE-86 resolved the caller's bound here and applied it to the `managers` list ALONE; `stores`,
`markets` and `reps` — the three controls every adopter has always rendered — stayed org-wide.

THE FIXTURE IS DELIBERATELY THE ONE §CORE-86 ALREADY BUILT, imported rather than copied: three
tenants with three vocabularies, RBAC enforcement on, and a store-scoped caller whose bound comes
from EVIDENCE (a seeded shift), not from their login pin. A second fixture describing the same
tenants is the second copy this whole change exists to remove.

WHAT THIS PINS, each one otherwise a live defect:
  · A BOUNDED CALLER IS OFFERED ONLY THEIR OWN STORES (B1 IS the owner's defect).
  · AND ONLY THE MARKETS THOSE STORES CARRY — a market whose every store was taken away is not
    offered, and the market list does not empty for a caller who plainly has stores.
  · AND ONLY THE PEOPLE THEY MAY READ — a self-scoped rep is offered themselves alone.
  · AN UNBOUNDED ADMIN IS UNCHANGED, option for option. The fix may not cost an administrator a
    single row, or it is a regression wearing a fix's clothes.
  · ONE TENANT'S OPTIONS NEVER REACH ANOTHER'S (project rule 2026-10-30), measured against each
    tenant's OWN vocabulary rather than the house org's.
  · THE BOUND IS NOT READ FOR TRUTHINESS: a caller bounded to NOTHING is offered nothing, never
    everything ([[bound-and-filter-are-two-facts]]).
"""
import pytest

from tests.integration.test_filter_options_managers import (  # noqa: F401 - `wired` is a fixture
    ADMIN, DM, OWN_STORES, REP, TENANTS, UNREACHED, _as, wired,
)

OPTIONS = "/api/v1/core/filter-options"


def _opts(api_client, wired, org, who):
    r = api_client.get(OPTIONS, params={"org_id": org}, headers=_as(wired, org, who))
    assert r.status_code == 200, r.text
    return r.json()


def _store_keys(payload):
    return {str(o.get("store") or "").strip() for o in payload["stores"]}


# ── §A AN UNBOUNDED ADMIN IS UNCHANGED ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_A1_an_admin_is_offered_every_store_in_their_tenant(wired, api_client, org):
    keys = _store_keys(_opts(api_client, wired, org, ADMIN))
    for code in OWN_STORES[org] + [UNREACHED[org]]:
        assert any(code in k or k in f"{code} Street" for k in keys), f"{code} missing from {keys}"


@pytest.mark.parametrize("org", TENANTS)
def test_A2_an_admin_is_told_they_are_unbounded(wired, api_client, org):
    scope = _opts(api_client, wired, org, ADMIN)["scope"]
    assert scope["restricted"] is False
    assert scope["people_restricted"] is False


@pytest.mark.parametrize("org", TENANTS)
def test_A3_an_admin_keeps_the_whole_market_vocabulary(wired, api_client, org):
    assert _opts(api_client, wired, org, ADMIN)["markets"] == [f"Market {org[-2:]}"]


# ── §B THE DEFECT: a bounded caller was offered everything ───────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_B1_a_bounded_caller_is_offered_only_the_stores_in_their_bound(wired, api_client, org):
    """B1 IS the owner's report. The DM's bound is one store (one seeded shift); before this change
    this list was the whole tenant."""
    admin_keys = _store_keys(_opts(api_client, wired, org, ADMIN))
    dm_keys = _store_keys(_opts(api_client, wired, org, DM))
    assert dm_keys < admin_keys, f"not narrowed: {dm_keys} vs {admin_keys}"
    assert len(dm_keys) == 1, dm_keys
    assert UNREACHED[org] not in " ".join(dm_keys)


@pytest.mark.parametrize("org", TENANTS)
def test_B2_a_bounded_caller_is_told_the_lists_are_bounded(wired, api_client, org):
    assert _opts(api_client, wired, org, DM)["scope"]["restricted"] is True


@pytest.mark.parametrize("org", TENANTS)
def test_B3_the_markets_offered_are_those_the_surviving_stores_carry(wired, api_client, org):
    d = _opts(api_client, wired, org, DM)
    assert d["markets"] == [f"Market {org[-2:]}"], d["markets"]
    carried = {str(o.get("market") or "") for o in d["stores"]}
    assert set(d["markets"]) <= carried | {""}


@pytest.mark.parametrize("org", TENANTS)
def test_B4_a_self_scoped_rep_is_offered_only_themselves(wired, api_client, org):
    """The rep bound is `schedule_emp_ids`, the one home for whose rows are mine — never a second
    derivation off the store bound, because a self rep's two answers differ."""
    ids = [r["id"] for r in _opts(api_client, wired, org, REP)["reps"]]
    assert ids == [f"{REP} of {org[-2:]}"], ids


@pytest.mark.parametrize("org", TENANTS)
def test_B5_an_admin_is_offered_the_whole_roster(wired, api_client, org):
    ids = [r["id"] for r in _opts(api_client, wired, org, ADMIN)["reps"]]
    assert len(ids) > 1 and f"Rep One {org[-2:]}" in ids, ids


# ── §C NO TENANT'S OPTIONS REACH ANOTHER'S ───────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_C1_no_other_tenants_store_is_offered(wired, api_client, org):
    keys = " ".join(_store_keys(_opts(api_client, wired, org, ADMIN)))
    for other in TENANTS:
        if other == org:
            continue
        for code in OWN_STORES[other] + [UNREACHED[other]]:
            assert code not in keys, f"{other}'s {code} leaked into {org}"


@pytest.mark.parametrize("org", TENANTS)
def test_C2_no_other_tenants_market_or_person_is_offered(wired, api_client, org):
    d = _opts(api_client, wired, org, ADMIN)
    for other in TENANTS:
        if other == org:
            continue
        assert f"Market {other[-2:]}" not in d["markets"]
        assert all(other[-2:] not in str(r["id"]).split()[-1] for r in d["reps"])


# ── §D THE BOUND IS NEVER READ FOR TRUTHINESS ────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_D1_a_caller_bounded_to_nothing_is_offered_nothing(wired, api_client, monkeypatch, org):
    """An EMPTY bound is exhaustive. `if bound:` would read "you may see nothing" as "nothing was
    asked" and hand this caller the whole tenant — which is the defect, not the fix."""
    import app.modules.storeops.router as so
    monkeypatch.setattr(so, "scope_keyset", lambda *a, **k: set())
    monkeypatch.setattr(so, "schedule_emp_ids", lambda *a, **k: set())
    d = _opts(api_client, wired, org, DM)
    assert d["stores"] == [] and d["markets"] == [] and d["reps"] == []
    assert d["scope"]["restricted"] is True


@pytest.mark.parametrize("org", TENANTS)
def test_D2_an_unresolvable_bound_leaves_the_lists_as_the_tenants(wired, api_client, monkeypatch, org):
    """Best effort, like every other source on this endpoint: a bound that cannot be resolved must
    not blank a working page. That is today's behaviour and it stays."""
    import app.modules.storeops.router as so

    def _boom(*a, **k):
        raise RuntimeError("bound unavailable")

    monkeypatch.setattr(so, "scope_keyset", _boom)
    d = _opts(api_client, wired, org, DM)
    assert len(d["stores"]) >= len(OWN_STORES[org])
    assert d["scope"]["restricted"] is False
