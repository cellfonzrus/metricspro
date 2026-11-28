"""Integration: the storevisit visit writes ASK WHO IS CALLING, through the REAL app (§CORE-55).

Real routing, real middleware, the real endpoint bodies, over the in-memory database double
(docs/TESTING.md — there is no staging Supabase).

WHAT THIS COVERS THAT THE LOCK CANNOT. `harness_storevisit_route_authority.py` reads the SOURCE and
proves the call is present — a text fact. These tests drive the real route and prove the BEHAVIOUR:
an individual contributor is refused, NOTHING is written, a manager is allowed, and — the half that
matters just as much (★ NO LOCKOUT ★, index §22) — the district manager whose job this is keeps the
whole screen.

THE ONE HOME'S ANSWER IS STUBBED, NOT RE-SPELLED. Each test patches the input the gate reads
(`role_is_self_scoped`, `_caller_app_user`) rather than asserting a role NAME here, so what is
proved is that THE ROUTE ASKS — not that a second copy of the rule lives in a test. The gate is
storeops', so it is patched where it is DEFINED and reached through storevisit's import of it.

NEGATIVE CONTROL. Every refusal is paired with the pre-fix world: the gate monkeypatched to a
pass-through, the SAME request, and the write landing. Without it these tests would be evidence of
nothing — a 403 for some other reason reads exactly the same.
"""
import pytest

ORG_A = "00000000-0000-0000-0000-000000000001"

SV = "app.modules.storevisit.router"
SO = "app.modules.storeops.router"

H = {"Authorization": "Bearer probe-token"}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr(f"{SV}.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("public.store_visits", [
        {"id": "v1", "org_id": ORG_A, "store_code": "7710", "market": "Brooklyn",
         "dm_name": "Dana", "plan_rep_signed": False, "plan_dm_signed": False}])
    fake_supabase.seed("public.store_visit_responses", [])
    fake_supabase.seed("public.store_visit_action_items", [])
    fake_supabase.seed("public.store_visit_plan", [])
    return fake_supabase


def _as_individual_contributor(monkeypatch):
    """The Manan shape: a login the org resolves, whose role is scope `self`."""
    monkeypatch.setattr(f"{SO}._caller_app_user",
                        lambda *a, **k: {"org_id": ORG_A, "role": "sales_rep",
                                         "employee_id": "E100", "email": "ada@x.test"})
    monkeypatch.setattr(f"{SO}.role_is_self_scoped", lambda org, role: True)


def _as_district_manager(monkeypatch):
    """The person whose JOB this is — must keep every one of these routes."""
    monkeypatch.setattr(f"{SO}._caller_app_user",
                        lambda *a, **k: {"org_id": ORG_A, "role": "district_manager",
                                         "employee_id": "E900", "email": "dm@x.test"})
    monkeypatch.setattr(f"{SO}.role_is_self_scoped", lambda org, role: False)


def _ungate(monkeypatch):
    """The PRE-FIX world — the gate as a pass-through, which is what shipped until 2026-11-28."""
    monkeypatch.setattr(f"{SV}.require_not_individual_contributor", lambda *a, **k: None)


# ── the seven writes, as the siblings they are ───────────────────────────────────────────────────
# One gated and its twin left open is the same defect wearing a hat, so they are asserted together.
WRITES = [
    ("post", "/api/v1/storevisit/visits", {"store_code": "7710", "market": "Brooklyn"}),
    ("patch", "/api/v1/storevisit/visits/v1", {"extra_notes": "hello"}),
    ("post", "/api/v1/storevisit/visits/v1/submit", None),
    ("put", "/api/v1/storevisit/visits/v1/action-items", {"items": []}),
    ("put", "/api/v1/storevisit/visits/v1/action-plan", {"plan": []}),
    ("post", "/api/v1/storevisit/visits/v1/signoff", {"who": "dm", "name": "Dana", "signed": True}),
]


@pytest.mark.parametrize("method,path,body", WRITES)
def test_every_visit_write_refuses_an_individual_contributor(
        wired, api_client, monkeypatch, method, path, body):
    _as_individual_contributor(monkeypatch)
    kw = {"headers": H}
    if body is not None:
        kw["json"] = body
    r = getattr(api_client, method)(f"{path}?org_id={ORG_A}", **kw)
    assert r.status_code == 403, f"{method.upper()} {path} -> {r.status_code}: {r.text}"
    assert "manager action" in r.text


@pytest.mark.parametrize("method,path,body", WRITES)
def test_negative_control_without_the_gate_the_same_request_is_accepted(
        wired, api_client, monkeypatch, method, path, body):
    """The pre-fix world. Without this, a 403 from any other cause would read as a pass."""
    _as_individual_contributor(monkeypatch)
    _ungate(monkeypatch)
    kw = {"headers": H}
    if body is not None:
        kw["json"] = body
    r = getattr(api_client, method)(f"{path}?org_id={ORG_A}", **kw)
    assert r.status_code != 403, (
        f"{method.upper()} {path} still 403 with the gate removed — the gate is not what "
        f"refused, so the paired test proves nothing: {r.text}")


@pytest.mark.parametrize("method,path,body", WRITES)
def test_no_lockout_a_district_manager_keeps_every_visit_write(
        wired, api_client, monkeypatch, method, path, body):
    """★ NO LOCKOUT ★ — gating a write must never take the screen from the people whose job it is."""
    _as_district_manager(monkeypatch)
    kw = {"headers": H}
    if body is not None:
        kw["json"] = body
    r = getattr(api_client, method)(f"{path}?org_id={ORG_A}", **kw)
    assert r.status_code != 403, f"{method.upper()} {path} locked out a DM: {r.text}"


def test_a_refused_signoff_writes_nothing(wired, api_client, monkeypatch):
    """The sign-off columns are the record that the action plan was agreed, so a refused call that
    still wrote would be the whole defect with a 403 painted on it."""
    _as_individual_contributor(monkeypatch)
    r = api_client.post(f"/api/v1/storevisit/visits/v1/signoff?org_id={ORG_A}",
                        json={"who": "dm", "name": "Mallory", "signed": True}, headers=H)
    assert r.status_code == 403
    row = [x for x in wired.rows("public.store_visits") if x["id"] == "v1"][0]
    assert not row.get("plan_dm_signed"), "a refused sign-off still signed"
    assert not row.get("plan_dm_signed_by")


def test_a_refused_patch_writes_nothing(wired, api_client, monkeypatch):
    _as_individual_contributor(monkeypatch)
    r = api_client.patch(f"/api/v1/storevisit/visits/v1?org_id={ORG_A}",
                         json={"extra_notes": "tampered"}, headers=H)
    assert r.status_code == 403
    row = [x for x in wired.rows("public.store_visits") if x["id"] == "v1"][0]
    assert row.get("extra_notes") != "tampered", "a refused edit still edited"


def test_the_gate_fails_open_for_an_unidentifiable_caller(wired, api_client, monkeypatch):
    """The gate's documented behaviour (storeops/router, 2026-11-20): a request with no recognised
    app_user row is the TENANT boundary's job, not this gate's. Pinned so that wiring storevisit to
    it never becomes the thing that strands an in-process sweep or a tenant with logins off."""
    monkeypatch.setattr(f"{SO}._caller_app_user", lambda *a, **k: None)
    r = api_client.patch(f"/api/v1/storevisit/visits/v1?org_id={ORG_A}",
                         json={"extra_notes": "ok"}, headers=H)
    assert r.status_code != 403, r.text


def test_the_settings_writes_keep_their_own_older_gate(wired, api_client, monkeypatch):
    """storevisit's four SETTINGS writes already asked, through `_can_edit_visit_setting`. This PR
    must not have replaced that answer with a second one."""
    monkeypatch.setattr(f"{SV}._caller_perms", lambda *a, **k: {})
    r = api_client.put(f"/api/v1/storevisit/config?org_id={ORG_A}", json={}, headers=H)
    assert r.status_code == 403, r.text
    assert "permission-restricted" in r.text
