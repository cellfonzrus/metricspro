"""Integration: a POS RECORD read is bounded by the caller's store span (index §POS-21).

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT. `tests/unit/test_pos_store_bound.py` hands the one home
a keyset and a row and checks the answer. It cannot see whether the ENDPOINTS reach for it, and that
is the whole defect: the rule was wired into `GET /pos/sales` and not into `GET /pos/sales/{id}`,
which took no `authorization` parameter at all. So these send a real request for another store's
record and assert a 403 instead of a row — and send the caller's OWN record and assert it still
arrives, because ★ NO LOCKOUT ★ carries the same weight as a leak.

MULTI-TENANT (project rule, 2026-10-30). Every case runs for THREE orgs of different shapes: a
tenant with several stores, a single-store tenant, and a tenant whose POS records carry no store at
all — the last is not an edge case, it is `pos.checkout`'s own default and the live majority
(§POS-17 measured 4,603 of 4,605 sales that way), so it is where a careless bound becomes a lockout.
A record of one tenant must never be reachable from another tenant's request.
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
SOLO = "11111111-2222-3333-4444-555555555555"
BARE = "99999999-8888-7777-6666-555555555555"

# Record ids are REAL uuids on purpose: every one of these columns is a Postgres
# `uuid`, so a test double minting "sale-mine" would prove the bound against an id the
# database could never hold — and would walk straight past §CORE-71's shape refusal.
ACT_MINE = "b0000000-0000-4000-8000-000000000001"
ACT_THEIRS = "b0000000-0000-4000-8000-000000000002"
IMP_MINE = "c0000000-0000-4000-8000-000000000001"
IMP_THEIRS = "c0000000-0000-4000-8000-000000000002"
NOTE_ID = "f0000000-0000-4000-8000-000000000001"
SALE_MINE = "a0000000-0000-4000-8000-000000000001"
SALE_NOSTORE = "a0000000-0000-4000-8000-000000000004"
SALE_SOLO = "a0000000-0000-4000-8000-000000000003"
SALE_THEIRS = "a0000000-0000-4000-8000-000000000002"
SESS_MINE = "d0000000-0000-4000-8000-000000000001"
SESS_THEIRS = "d0000000-0000-4000-8000-000000000002"
TR_FOREIGN = "e0000000-0000-4000-8000-000000000002"
TR_IN = "e0000000-0000-4000-8000-000000000001"

SALES = [
    {"id": SALE_MINE, "org_id": HOUSE, "store_code": "B-1598", "total": 10.0, "status": "complete"},
    {"id": SALE_THEIRS, "org_id": HOUSE, "store_code": "B-2001", "total": 20.0, "status": "complete"},
    {"id": SALE_SOLO, "org_id": SOLO, "store_code": "L-01", "total": 30.0, "status": "complete"},
    {"id": SALE_NOSTORE, "org_id": BARE, "store_code": None, "total": 40.0, "status": "complete"},
]
ACTS = [
    {"id": ACT_MINE, "org_id": HOUSE, "store_code": "B-1598", "activation_number": "A1"},
    {"id": ACT_THEIRS, "org_id": HOUSE, "store_code": "B-2001", "activation_number": "A2"},
]
NOTES = [
    {"id": NOTE_ID, "org_id": HOUSE, "activation_id": ACT_THEIRS, "note": "another store's note"},
]
IMPORTS = [
    {"id": IMP_MINE, "org_id": HOUSE, "store_code": "B-1598", "customer_name": "Mine",
     "phone": "1", "imei": "", "device_name": "d", "total": 1.0, "status": "ok"},
    {"id": IMP_THEIRS, "org_id": HOUSE, "store_code": "B-2001", "customer_name": "Theirs",
     "phone": "2", "imei": "", "device_name": "d", "total": 2.0, "status": "ok"},
]
SESSIONS = [
    {"id": SESS_MINE, "org_id": HOUSE, "store_code": "B-1598", "register_number": 1,
     "status": "open", "opening_float": 100.0, "opened_at": "2026-12-01T09:00:00Z"},
    {"id": SESS_THEIRS, "org_id": HOUSE, "store_code": "B-2001", "register_number": 1,
     "status": "open", "opening_float": 500.0, "opened_at": "2026-12-01T09:00:00Z"},
]
TRANSFERS = [
    {"id": TR_IN, "org_id": HOUSE, "from_store_code": "B-2001", "to_store_code": "B-1598",
     "transfer_number": "T1", "status": "sent"},
    {"id": TR_FOREIGN, "org_id": HOUSE, "from_store_code": "B-2001", "to_store_code": "B-3003",
     "transfer_number": "T2", "status": "sent"},
]


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    from app.modules.pos import router as pos_router
    monkeypatch.setattr("app.modules.pos.router.get_supabase", lambda: fake_supabase)
    app_module.dependency_overrides[pos_router._require_pos_access] = lambda: None
    monkeypatch.setattr("app.modules.pos.router._caller_ctx",
                        lambda *a, **k: {"super_admin": False, "perms": {}, "role": "manager"})
    monkeypatch.setattr("app.modules.pos.router._caller_employee", lambda *a, **k: "E240")
    monkeypatch.setattr("app.modules.pos.router._caller_store_keyset", lambda *a, **k: None)
    fake_supabase.seed("pos.sales", SALES)
    fake_supabase.seed("pos.sale_items", [])
    fake_supabase.seed("pos.sale_payments", [])
    fake_supabase.seed("pos.activations", ACTS)
    fake_supabase.seed("pos.activation_notes", NOTES)
    fake_supabase.seed("pos.trade_ins", [])
    fake_supabase.seed("pos.receipt_imports", IMPORTS)
    fake_supabase.seed("pos.register_sessions", SESSIONS)
    fake_supabase.seed("pos.store_transfers", TRANSFERS)
    fake_supabase.seed("pos.store_transfer_items", [])
    fake_supabase.seed("pos.products", [])
    yield fake_supabase
    app_module.dependency_overrides.clear()


def _scoped(monkeypatch, keys):
    monkeypatch.setattr("app.modules.pos.router._caller_store_keyset",
                        lambda *a, **k: set(keys) if keys is not None else None)


REFUSAL = "that store is outside your reporting span"


# ── §A. the record read a one-store cashier must NOT be served ───────────────────────────────────
@pytest.mark.parametrize("path", [
    f"/api/v1/pos/sales/{SALE_THEIRS}",
    f"/api/v1/pos/sales/{SALE_THEIRS}/receipt",
    f"/api/v1/pos/activations/{ACT_THEIRS}",
    f"/api/v1/pos/activations/{ACT_THEIRS}/notes",
    f"/api/v1/pos/receipt-imports/{IMP_THEIRS}",
])
def test_A1_another_stores_record_is_refused(wired, api_client, monkeypatch, path):
    """The measured hole: a cashier granted B-1598 typing B-2001's record id."""
    _scoped(monkeypatch, {"B-1598"})
    res = api_client.get(path, params={"org_id": HOUSE})
    assert res.status_code == 403, f"{path} -> {res.status_code} {res.text[:200]}"
    assert REFUSAL in res.text


def test_A2_another_registers_drawer_cash_is_refused(wired, api_client, monkeypatch):
    _scoped(monkeypatch, {"B-1598"})
    res = api_client.get("/api/v1/pos/register/drawer-cash",
                         params={"org_id": HOUSE, "session_id": SESS_THEIRS})
    assert res.status_code == 403 and REFUSAL in res.text


def test_A3_a_typed_store_in_the_register_read_is_bounded_too(wired, api_client, monkeypatch):
    _scoped(monkeypatch, {"B-1598"})
    res = api_client.get("/api/v1/pos/register/session",
                         params={"org_id": HOUSE, "store_code": "B-2001"})
    assert res.status_code == 403 and REFUSAL in res.text


def test_A4_the_refusal_names_no_store(wired, api_client, monkeypatch):
    """A refusal that echoes the id or the code back confirms the record exists."""
    _scoped(monkeypatch, {"B-1598"})
    res = api_client.get(f"/api/v1/pos/sales/{SALE_THEIRS}", params={"org_id": HOUSE})
    assert "B-2001" not in res.text and SALE_THEIRS not in res.text


# ── §B. ★ NO LOCKOUT ★ — the caller's own records still arrive ───────────────────────────────────
def test_B1_the_cashiers_OWN_sale_receipt_and_activation_still_arrive(wired, api_client, monkeypatch):
    _scoped(monkeypatch, {"B-1598"})
    assert api_client.get(f"/api/v1/pos/sales/{SALE_MINE}",
                          params={"org_id": HOUSE}).status_code == 200
    assert api_client.get(f"/api/v1/pos/activations/{ACT_MINE}",
                          params={"org_id": HOUSE}).status_code == 200
    assert api_client.get(f"/api/v1/pos/receipt-imports/{IMP_MINE}",
                          params={"org_id": HOUSE}).status_code == 200


def test_B2_an_unrestricted_caller_reads_every_record(wired, api_client, monkeypatch):
    _scoped(monkeypatch, None)
    for sid in (SALE_MINE, SALE_THEIRS):
        assert api_client.get(f"/api/v1/pos/sales/{sid}",
                              params={"org_id": HOUSE}).status_code == 200


def test_B3_a_sale_with_NO_store_is_still_readable_which_is_the_lockout_half(wired, api_client,
                                                                            monkeypatch):
    """`pos.checkout` writes NULL whenever the caller omits the store, and that is the live
    majority. Refusing those would take the Print button from the cashier who rang the sale."""
    _scoped(monkeypatch, {"V-01"})
    assert api_client.get(f"/api/v1/pos/sales/{SALE_NOSTORE}",
                          params={"org_id": BARE}).status_code == 200


def test_B4_a_transfer_is_readable_from_EITHER_end(wired, api_client, monkeypatch):
    """The receiving store must see its own incoming transfer; refusing it is a lockout."""
    _scoped(monkeypatch, {"B-1598"})
    assert api_client.get(f"/api/v1/pos/transfers/{TR_IN}",
                          params={"org_id": HOUSE}).status_code == 200
    res = api_client.get(f"/api/v1/pos/transfers/{TR_FOREIGN}", params={"org_id": HOUSE})
    assert res.status_code == 403 and REFUSAL in res.text


# ── §C. the list and the record now agree ────────────────────────────────────────────────────────
def test_C1_a_record_the_list_hides_is_a_record_the_by_id_read_refuses(wired, api_client,
                                                                       monkeypatch):
    """THE class, asserted as one sentence: the two reads cannot disagree about one row."""
    _scoped(monkeypatch, {"B-1598"})
    listed = {s["id"] for s in api_client.get("/api/v1/pos/sales",
                                             params={"org_id": HOUSE}).json()["sales"]}
    assert listed == {SALE_MINE}
    assert api_client.get(f"/api/v1/pos/sales/{SALE_MINE}",
                          params={"org_id": HOUSE}).status_code == 200
    assert api_client.get(f"/api/v1/pos/sales/{SALE_THEIRS}",
                          params={"org_id": HOUSE}).status_code == 403


def test_C2_the_imported_receipt_search_is_bounded_even_with_no_filter_typed(wired, api_client,
                                                                            monkeypatch):
    """`store_code` on that search is the CALLER'S FILTER; omitting it used to ask for every store's
    imported receipts — customer name, phone and device on each — and get them."""
    _scoped(monkeypatch, {"B-1598"})
    rows = api_client.get("/api/v1/pos/receipt-imports",
                          params={"org_id": HOUSE}).json()["receipt_imports"]
    assert [r["id"] for r in rows] == [IMP_MINE]
    assert "Theirs" not in str(rows)


# ── §D. the tenant boundary, which a store bound must never stand in for ─────────────────────────
def test_D1_one_tenants_record_is_not_reachable_from_another_tenants_request(wired, api_client,
                                                                            monkeypatch):
    _scoped(monkeypatch, None)
    assert api_client.get(f"/api/v1/pos/sales/{SALE_SOLO}",
                          params={"org_id": HOUSE}).status_code == 404
    assert api_client.get(f"/api/v1/pos/sales/{SALE_MINE}",
                          params={"org_id": SOLO}).status_code == 404


def test_D2_a_single_store_tenants_own_sale_is_served_to_its_own_cashier(wired, api_client,
                                                                        monkeypatch):
    _scoped(monkeypatch, {"L-01"})
    assert api_client.get(f"/api/v1/pos/sales/{SALE_SOLO}",
                          params={"org_id": SOLO}).status_code == 200


def test_D3_a_foreign_stores_keyset_never_opens_another_tenants_record(wired, api_client,
                                                                       monkeypatch):
    """One tenant's store code in the span must not reach another tenant's row even by name."""
    _scoped(monkeypatch, {"B-1598"})
    assert api_client.get(f"/api/v1/pos/sales/{SALE_SOLO}",
                          params={"org_id": SOLO}).status_code == 403


# ── §E lives elsewhere, on purpose ───────────────────────────────────────────────────────────────
# The OTHER finding of access-probe run 352 — 16 of this module's 17 by-id reads answered a masked
# 500 on an id the column cannot hold (§CORE-71) — is pinned in
# `test_a_gate_refuses_an_id_it_cannot_store_endpoint.py`, the existing home of that class, because
# only its store double RAISES on an uncastable filter the way PostgREST does. Asserting it against
# THIS file's double would pass with the guard removed: the double accepts any id, which is exactly
# why eleven in-process proofs of these routes never saw the defect.
