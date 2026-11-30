"""Integration: the supply VENDOR-ACTING writes ask who is calling, through the REAL app (§CORE-57.1).

Real routing, real middleware, the real endpoint bodies, over the in-memory database double
(docs/TESTING.md — there is no staging Supabase).

WHAT THIS COVERS THAT THE LOCK CANNOT. `harness_route_authority_platform.py` reads the SOURCE and
proves the gate call is present — a text fact, and one that until this change a DOCSTRING could
satisfy (§CORE-57.5). These tests drive the real route and prove the BEHAVIOUR: a caller without
the authority is refused, the vendor is never reached, the purchase order is not written — and
★ NO LOCKOUT ★, the buyer and the vendor admin whose job this is keep both buttons.

THE GATE'S ANSWER IS STUBBED, NOT RE-SPELLED. Each test patches the input the gate reads
(`_can_edit_setting`, `_resolve_caller`) rather than asserting a role NAME here, so what is proved
is that THE ROUTE ASKS — not that a second copy of the rule now lives in a test.

NEGATIVE CONTROL. Every refusal is paired with the pre-fix world: the gate monkeypatched to a
pass-through, the SAME request, and the route getting past the gate. Without it a 403 from any
other cause would read exactly the same.
"""
import pytest

ORG_A = "00000000-0000-0000-0000-000000000001"

SUP = "app.modules.supply.router"
CORE = "app.modules.core.router"
PO = "app.modules.asset.purchase_orders"

H = {"Authorization": "Bearer probe-token"}

# The two routes this change gates, with the gate each one asks. Asserted TOGETHER because one
# gated and its sibling left open is the same defect wearing a hat (CLAUDE.md).
GATED = [
    ("post", "/api/v1/supply/vendors/v1/catalog/read", None),
    ("post", "/api/v1/supply/orders/po1/capture", None),
]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr(f"{SUP}.get_supabase", lambda: fake_supabase)
    monkeypatch.setattr(f"{PO}.sb", lambda: fake_supabase, raising=False)
    # The module entitlement is the ROUTER's dependency and is not what these tests are about.
    monkeypatch.setattr("app.modules.core.entitlements.module_enabled",
                        lambda *a, **k: True, raising=False)
    fake_supabase.seed("public.po_vendor", [
        {"id": "v1", "org_id": ORG_A, "name": "A vendor", "is_active": True,
         "data_source_id": "ds1", "portal_url": "https://vendor.test/login",
         "portal_config": {}, "catalog_urls": []}])
    fake_supabase.seed("public.purchase_orders", [
        {"id": "po1", "org_id": ORG_A, "vendor_id": "v1", "status": "draft",
         "vendor_order_ref": None}])
    fake_supabase.seed("public.purchase_order_lines", [])
    return fake_supabase


def _caller(monkeypatch, *, may: bool):
    """A login the org resolves, with or without the authority the gates read."""
    monkeypatch.setattr(f"{CORE}._uid_from_token", lambda *a, **k: "uid-1")
    monkeypatch.setattr(f"{CORE}._resolve_caller",
                        lambda *a, **k: {"org_id": ORG_A, "role": "store_manager",
                                         "employee_id": "E100", "email": "ada@x.test"})
    monkeypatch.setattr(f"{CORE}._can_edit_setting", lambda caller, area: may)


def _never_reach_the_vendor(monkeypatch):
    """A tripwire where the money/credential act would happen. If the gate lets a refused caller
    past, this raises and the test says so loudly instead of passing on a 400 from somewhere else."""
    def _boom(*a, **k):
        raise AssertionError("the vendor was reached by a caller the gate should have refused")
    monkeypatch.setattr("app.core.service_role.require_browser_service", _boom, raising=False)
    monkeypatch.setattr("app.modules.commcalc.router.live_login_start", _boom, raising=False)


@pytest.mark.parametrize("method,path,body", GATED)
def test_a_caller_without_the_authority_is_refused(wired, api_client, monkeypatch,
                                                   method, path, body):
    _caller(monkeypatch, may=False)
    _never_reach_the_vendor(monkeypatch)
    kw = {"headers": H}
    if body is not None:
        kw["json"] = body
    r = getattr(api_client, method)(f"{path}?org_id={ORG_A}", **kw)
    assert r.status_code == 403, f"{method.upper()} {path} -> {r.status_code}: {r.text}"


@pytest.mark.parametrize("method,path,body", GATED)
def test_negative_control_without_the_gate_the_same_request_gets_past_it(
        wired, api_client, monkeypatch, method, path, body):
    """The pre-fix world — both routes asked nobody. Without this pairing, a 403 from any other
    cause would read as a pass and these tests would be evidence of nothing."""
    _caller(monkeypatch, may=False)
    monkeypatch.setattr(f"{SUP}._require_vendor_admin", lambda *a, **k: None)
    monkeypatch.setattr(f"{SUP}._require_buyer", lambda *a, **k: None)
    kw = {"headers": H}
    if body is not None:
        kw["json"] = body
    r = getattr(api_client, method)(f"{path}?org_id={ORG_A}", **kw)
    assert r.status_code != 403, (
        f"{method.upper()} {path} is still 403 with the gate removed — the gate is not what "
        f"refused, so the paired test proves nothing: {r.text}")


@pytest.mark.parametrize("method,path,body", GATED)
def test_no_lockout_the_person_whose_job_it_is_keeps_both_buttons(
        wired, api_client, monkeypatch, method, path, body):
    """★ NO LOCKOUT ★ (index §22) — gating an act must never take the screen from its owner. The
    gate chosen for `catalog/read` is the one every OTHER button on /supply/vendors already asks,
    so a vendor admin loses nothing."""
    _caller(monkeypatch, may=True)
    kw = {"headers": H}
    if body is not None:
        kw["json"] = body
    r = getattr(api_client, method)(f"{path}?org_id={ORG_A}", **kw)
    assert r.status_code != 403, f"{method.upper()} {path} locked out its own owner: {r.text}"


def test_a_refused_capture_writes_nothing_to_the_purchase_order(wired, api_client, monkeypatch):
    """`capture` flips a PO to `submitted` and records the vendor's order reference. A refused call
    that still wrote would be the whole defect with a 403 painted on it."""
    _caller(monkeypatch, may=False)
    _never_reach_the_vendor(monkeypatch)
    r = api_client.post(f"/api/v1/supply/orders/po1/capture?org_id={ORG_A}", headers=H)
    assert r.status_code == 403
    row = [x for x in wired.rows("public.purchase_orders") if x["id"] == "po1"][0]
    assert row.get("status") == "draft", "a refused capture still moved the order"
    assert not row.get("vendor_order_ref"), "a refused capture still recorded a vendor reference"


def test_the_vendor_admin_gate_degrades_open_for_an_unidentifiable_caller(
        wired, api_client, monkeypatch):
    """The CHOSEN gate's documented behaviour, pinned so it is a decision and not a surprise.

    `_require_vendor_admin` → `asset.purchase_orders._require_po_admin` returns without refusing
    when the caller cannot be resolved at all (RBAC off), deliberately, so that the house org is
    never locked out of its own vendor list. That is why a STRANGER is stopped by the tenant
    middleware and not by this gate — measured on production 2026-11-29: every supply path answered
    a request with no `Authorization` header `401 {"detail":"authentication required"}`, which is a
    fact about the deployed middleware that no in-process test can establish (§CORE-42, the whole
    reason the outside probe exists). Pinned here so that anyone tightening this gate to
    `_require_buyer` — the owner's call, stated in the PR — sees what they are changing."""
    monkeypatch.setattr(f"{CORE}._uid_from_token", lambda *a, **k: None)
    _never_reach_the_vendor(monkeypatch)
    r = api_client.post(f"/api/v1/supply/vendors/nope/catalog/read?org_id={ORG_A}", headers=H)
    assert r.status_code != 403, (
        "the vendor-admin gate refused an unresolvable caller — that is a change of policy for "
        f"every caller of _require_po_admin, not just this route: {r.text}")
