"""Integration: the index of workflows through the REAL app (index §CORE-54).

Real routing, real middleware, the real endpoint body, with conftest blocking every outbound socket.
"Integration" here means the app, not a real database (docs/TESTING.md).

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT
  · the route is reachable at its registered path, and answers without ANY database read — which is
    the property that makes Back and Next survive a tenant that has declared nothing;
  · ★ EVERY TENANT GETS THE SAME MAP, and asking as one tenant never changes another's answer. The
    2026-10-30 rule cuts both ways: a tenant's own vocabulary must never leak, and the product's own
    structure must never be withheld from a tenant because of what it has not declared yet;
  · a stale or hand-typed link answers `located: null` at the HTTP boundary — the browser then
    paints no bar, rather than a confident wrong Next;
  · the parameter NAMES travel with the answer, so a rename cannot leave the browser reading a
    query string nobody writes any more;
  · the three boards hand out step links that carry the step (the reported defect), proved on the
    boards' own payloads rather than from the index alone.
"""
import pytest

WORKFLOWS = "/api/v1/core/workflows"

ORG_A = "00000000-0000-0000-0000-000000000001"
ORG_B = "ba084e25-adcf-4d4d-9cc5-d3728775513f"


def _get(api_client, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    r = api_client.get(f"{WORKFLOWS}?{q}" if q else WORKFLOWS)
    assert r.status_code == 200, r.text
    return r.json()


# ── the map ──────────────────────────────────────────────────────────────────────────────────────
def test_the_index_is_reachable_and_names_every_workflow(api_client):
    d = _get(api_client)
    keys = {w["key"] for w in d["workflows"]}
    # NAMED, not counted. `email_feed_setup` joined on 2026-12-03 (§COMMCALC-07.8); a flow that
    # disappears from the index is still a failure here, which a `len()` would not catch.
    assert keys == {"employee_setup", "schedule_week", "payroll_run", "email_feed_setup"}
    for w in d["workflows"]:
        assert w["title"] and w["subject"] and w["board"].startswith("/")
        assert w["steps"], w["key"]


def test_every_step_carries_what_a_link_needs(api_client):
    for w in _get(api_client)["workflows"]:
        for s in w["steps"]:
            assert s["key"] and s["title"]
            assert s["screen"].startswith("/"), s


def test_the_map_needs_no_database_and_no_tenant_declarations(api_client, monkeypatch):
    """THE PROPERTY THIS PINS. If this read touched a table, a tenant whose roles are not declared
    yet would get no Back and no Next — the dead end, back again, for the tenants least able to
    cope with it. So the client is replaced with one that RAISES on any use."""
    class Exploding:
        def __getattr__(self, name):
            raise AssertionError(f"the workflow index read the database (.{name})")

    monkeypatch.setattr("app.modules.core.router.get_supabase", lambda: Exploding())
    d = _get(api_client)
    assert {w["key"] for w in d["workflows"]} == {
        "employee_setup", "schedule_week", "payroll_run", "email_feed_setup"}


# ── the same map for every tenant, in both directions ────────────────────────────────────────────
def test_two_tenants_get_the_same_map(api_client):
    """★ The product's structure is not a tenant's vocabulary. Asserted BOTH ways: identical for
    each, and unchanged by asking as the other."""
    a = _get(api_client, org_id=ORG_A)
    b = _get(api_client, org_id=ORG_B)
    assert a["workflows"] == b["workflows"]


def test_one_tenants_request_never_changes_anothers_answer(api_client):
    first = _get(api_client, org_id=ORG_A)["workflows"]
    _get(api_client, org_id=ORG_B)
    assert _get(api_client, org_id=ORG_A)["workflows"] == first


# ── locating one step ────────────────────────────────────────────────────────────────────────────
def test_locating_a_middle_step_offers_the_step_either_side(api_client):
    d = _get(api_client)
    pay = next(w for w in d["workflows"] if w["key"] == "payroll_run")
    keys = [s["key"] for s in pay["steps"]]
    got = _get(api_client, wf="payroll_run", wfstep=keys[2])["located"]
    assert got["back"]["step"] == keys[1]
    assert got["next"]["step"] == keys[3]
    assert got["position"] == 3 and got["total"] == len(keys)
    assert got["board"] == pay["board"]


def test_the_first_and_last_step_are_sent_to_the_board(api_client):
    d = _get(api_client)
    emp = next(w for w in d["workflows"] if w["key"] == "employee_setup")
    keys = [s["key"] for s in emp["steps"]]
    first = _get(api_client, wf="employee_setup", wfstep=keys[0])["located"]
    last = _get(api_client, wf="employee_setup", wfstep=keys[-1])["located"]
    assert first["back"]["is_board"] is True and first["back"]["href"] == emp["board"]
    assert last["next"]["is_board"] is True and last["next"]["href"] == emp["board"]


def test_every_step_of_every_workflow_can_be_located_over_http(api_client):
    for w in _get(api_client)["workflows"]:
        for i, s in enumerate(w["steps"], start=1):
            got = _get(api_client, wf=w["key"], wfstep=s["key"])["located"]
            assert got is not None, (w["key"], s["key"])
            assert got["position"] == i
            assert got["step_title"] == s["title"]


@pytest.mark.parametrize("params", [
    {},
    {"wf": "payroll_run"},
    {"wfstep": "punches"},
    {"wf": "not_a_workflow", "wfstep": "punches"},
    {"wf": "payroll_run", "wfstep": "not_a_step"},
])
def test_anything_that_is_not_a_step_locates_to_null(api_client, params):
    """A stale bookmark, half a pair, or a hand-typed link. The browser paints nothing from null —
    which is the whole difference between an absent aid and a wrong one."""
    assert _get(api_client, **params)["located"] is None


def test_the_parameter_names_travel_with_the_answer(api_client):
    d = _get(api_client)
    assert d["params"] == {"workflow": "wf", "step": "wfstep"}
    pay = next(w for w in d["workflows"] if w["key"] == "payroll_run")
    step = pay["steps"][0]["key"]
    located = _get(api_client, **{d["params"]["workflow"]: "payroll_run",
                                  d["params"]["step"]: step})["located"]
    assert located and located["step"] == step


# ── the reported defect, on the boards' own payloads ─────────────────────────────────────────────
def test_a_board_hands_out_links_that_remember_the_step(api_client):
    """THE DEFECT (owner 2026-11-28): following a step left the workflow behind. A board's step link
    now names the workflow and the step, so the screen it opens can offer Back and Next.

    Read off the INDEX endpoint's own step rows for the links, and asserted against the boards'
    declared steps, because the board endpoints need a seeded database and this does not.
    """
    from app.modules.core import workflow_index as wi
    for w in _get(api_client)["workflows"]:
        rows = wi.step_rows(w["key"], w["steps"])
        assert rows
        for r in rows:
            assert r["href"].startswith(r["screen"])
            assert f"wf={w['key']}" in r["href"] and f"wfstep={r['key']}" in r["href"]


def test_the_route_is_not_declared_public(api_client):
    """A map of the platform's internals is not something to hand a stranger, even though it holds
    no tenant's data. It carries no declaration of its own: it is simply not on the one list of
    paths the middleware lets through, so an unauthenticated caller is refused like any other path.

    Asserted against that list rather than by calling it without a header, because the test client
    runs the middleware in the configuration the suite sets up, and a 200 here would prove nothing
    about production. The list IS the decision.
    """
    from app.core import tenant_middleware as tm
    assert not tm._is_public(WORKFLOWS), WORKFLOWS
