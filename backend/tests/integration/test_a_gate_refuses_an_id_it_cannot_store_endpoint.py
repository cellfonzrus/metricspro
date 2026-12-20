"""Integration (§CORE-71): the SIX production paths that answered a masked 500, through the REAL app.

The unit proof pins the predicate and the three callers. This pins what a REAL request lands on, in
the production shape: **the store RAISES when the identifier cannot be cast**, exactly as PostgREST
does. If a handler still asks the store about an unstorable id, the double raises and the response is
a 500 — the defect, reproduced. Each path must instead answer its OWN refusal.

Measured on production 2026-12-06 before the fix (access probe run 341, module `chat`): a confined
NY LOGISTICS rep got `{"detail":"A system error occurred. Reference: …"}` from all six, while a
uuid-shaped id on the same paths got an honest `403 you are not a member of this conversation`.
"""
import pytest

ORG = "ba084e25-adcf-4d4d-9cc5-d3728775513f"
TOKEN = "Bearer rep"
UNSTORABLE = "zzz-not-an-id"
STORABLE = "55c5df6e-0f26-4cca-967b-485bd629c678"


ID_COLUMNS = ("id", "channel_id", "message_id", "task_id", "claim_id",
              # pos, added 2026-12-17 by access-probe run 352 (§POS-21): 16 of its 17 by-id
              # reads answered a masked 500 on an unstorable id, measured as the non-confined
              # admin the rep gate does not refuse. SAME class, SAME double, same file.
              "customer_id", "activation_id", "sale_id", "transfer_id", "import_id",
              "order_id",
              # the six modules access-probe run 355 measured (2026-12-20, §CORE-105). Each column
              # is a uuid, proved on production by the same path answering an honest 404 to
              # `00000000-0000-0000-0000-000000000099` and a masked 500 to `123`.
              "po_id", "case_id", "visit_id", "request_id")


class _Query:
    """A store that behaves like Postgres: a filter on a uuid column with a value it cannot cast
    RAISES, and every other read answers empty. Reaching the raise IS the defect."""

    def __init__(self):
        self._rows = []

    asked = []          # every id-column filter the app actually put to the store

    def _filter(self, column, value):
        from app.core import stored_id
        if column in ID_COLUMNS:
            _Query.asked.append((column, value))
        if column in ID_COLUMNS and not stored_id.can_name_a_stored_row(value):
            raise RuntimeError('invalid input syntax for type uuid: "%s"' % value)
        return self

    eq = _filter
    neq = _filter

    def __getattr__(self, _name):
        return lambda *a, **k: self

    def execute(self):
        from types import SimpleNamespace
        return SimpleNamespace(data=list(self._rows))


class _Store:
    def table(self, _name):
        return _Query()

    def schema(self, _name):
        return self

    def __getattr__(self, _name):
        return lambda *a, **k: _Query()


@pytest.fixture
def signed_in_rep(monkeypatch):
    """A confined employee whose identity resolves, pointed at a store that cannot be asked."""
    monkeypatch.setattr("app.modules.storeops.router._caller_identity",
                        lambda a: (ORG, "E297"), raising=False)
    monkeypatch.setattr("app.modules.hr.router._me_from_token",
                        lambda a: {"org_id": ORG, "employee_id": "E297"}, raising=False)
    monkeypatch.setattr("app.modules.storeops.router._require_member",
                        lambda *a, **k: None, raising=False)
    monkeypatch.setattr("app.modules.chat.router.sb", lambda: _Store(), raising=False)
    monkeypatch.setattr("app.modules.chat.router._is_chat_admin", lambda *a, **k: False,
                        raising=False)
    monkeypatch.setattr("app.modules.helpdesk.router.db",
                        lambda *a, **k: _Query(), raising=False)
    monkeypatch.setattr("app.modules.helpdesk.router._require_module", lambda *a, **k: None,
                        raising=False)
    monkeypatch.setattr("app.modules.hr.router._so", lambda: _Store(), raising=False)
    return {"Authorization": TOKEN}


# The six operations the sweep caught, each with the status its own refusal already uses.
SIX = [
    ("/api/v1/chat/channels/%s/messages", 403),
    ("/api/v1/chat/channels/%s/members", 403),
    ("/api/v1/chat/channels/%s/attachments/sign?path=x", 403),
    ("/api/v1/helpdesk/tickets/%s", 404),
    ("/api/v1/helpdesk/tickets/%s/attachments/%s/url", 404),
    ("/api/v1/hr/onboarding/me/task/%s/document/%s", 404),
]


@pytest.mark.parametrize("template,expected", SIX)
def test_an_unstorable_id_is_refused_not_crashed(api_client, signed_in_rep, template, expected):
    path = template.replace("%s", UNSTORABLE)
    r = api_client.get(path, headers=signed_in_rep)
    assert r.status_code != 500, f"{path} still asked the store: {r.text[:200]}"
    assert r.status_code == expected, f"{path} -> {r.status_code} {r.text[:200]}"


def test_the_refusal_does_not_say_which_kind_of_wrong_it_was(api_client, signed_in_rep):
    """No existence oracle: a malformed channel id and an unknown one get the SAME answer, so the
    status code cannot be used to tell which conversations exist."""
    r = api_client.get("/api/v1/chat/channels/%s/messages" % UNSTORABLE, headers=signed_in_rep)
    assert r.status_code == 403
    assert "not a member" in r.text


def test_the_guard_is_a_shape_check_and_not_a_new_gate(api_client, signed_in_rep):
    """NO LOCKOUT. A uuid-shaped id must still be PUT TO THE STORE — the guard refuses a shape the
    column cannot hold, it does not take a conversation away from its members. Proved by what the
    store was actually asked, not by the status code, because both answers are 403."""
    _Query.asked.clear()
    api_client.get("/api/v1/chat/channels/%s/messages" % UNSTORABLE, headers=signed_in_rep)
    assert not any(v == UNSTORABLE for _c, v in _Query.asked), (
        "an id the column cannot hold was handed to the store anyway: %r" % (_Query.asked,))

    _Query.asked.clear()
    r = api_client.get("/api/v1/chat/channels/%s/messages" % STORABLE, headers=signed_in_rep)
    assert any(v == STORABLE for _c, v in _Query.asked), (
        "a storable id was refused without ever asking the store — that is a lockout")
    assert r.status_code == 403


# ── pos (index §POS-21, access-probe run 352) ────────────────────────────────────────────────────
# Each entry is a by-id READ and the status ITS OWN "nothing found" answer already uses. The point of
# listing the status per route rather than asserting a blanket 404 is that `/customers/{id}/notes`
# answers `200 {"notes": []}` to an id that names nothing — it filters notes by the id and never asks
# whether the customer exists — so a 404 there would be an answer only an unstorable id can produce,
# which is the existence oracle this rule exists to close.
POS_BY_ID = [
    ("/api/v1/pos/sales/%s", 404),
    ("/api/v1/pos/sales/%s/receipt", 404),
    ("/api/v1/pos/sales/%s/amend-plan", 404),
    ("/api/v1/pos/sales/%s/amendments", 404),
    ("/api/v1/pos/activations/%s", 404),
    ("/api/v1/pos/activations/%s/notes", 404),
    ("/api/v1/pos/transfers/%s", 404),
    ("/api/v1/pos/receipt-imports/%s", 404),
    ("/api/v1/pos/receipt-imports/%s/print", 404),
    ("/api/v1/pos/customers/%s", 404),
    ("/api/v1/pos/customers/%s/notes", 200),
    ("/api/v1/pos/special-orders/%s", 404),
]


@pytest.fixture
def signed_in_pos(monkeypatch, app_module):
    """A signed-in POS user of a tenant, pointed at a store that cannot be asked. The gate here is
    `_require_pos_access` -> any signed-in member, so this is the caller the REP gate never refuses
    — which is precisely why the pos masked-500s went unmeasured for eleven probe runs."""
    from app.modules.pos import router as pos_router
    app_module.dependency_overrides[pos_router._require_pos_access] = lambda: None
    monkeypatch.setattr("app.modules.pos.router.get_supabase", lambda: _Store(), raising=False)
    monkeypatch.setattr("app.modules.pos.router._caller_store_keyset", lambda *a, **k: None,
                        raising=False)
    monkeypatch.setattr("app.modules.pos.router._caller_ctx",
                        lambda *a, **k: {"super_admin": True, "perms": {}, "role": "admin"},
                        raising=False)
    monkeypatch.setattr("app.modules.pos.router._caller_employee", lambda *a, **k: "E240",
                        raising=False)
    # pos imports `_require_member` BY NAME, so patching storeops' own attribute does not reach it —
    # and that gate runs before the shape check on `/customers/{id}` (membership first is right: an
    # unauthenticated caller learns nothing either way).
    monkeypatch.setattr("app.modules.pos.router._require_member", lambda *a, **k: None,
                        raising=False)
    yield {"Authorization": TOKEN}
    app_module.dependency_overrides.clear()


@pytest.mark.parametrize("template,expected", POS_BY_ID)
def test_a_pos_by_id_read_answers_an_unstorable_id(api_client, signed_in_pos, template, expected):
    path = template.replace("%s", UNSTORABLE)
    r = api_client.get(path, params={"org_id": ORG}, headers=signed_in_pos)
    assert r.status_code != 500, f"{path} still asked the store: {r.text[:200]}"
    assert r.status_code == expected, f"{path} -> {r.status_code} {r.text[:200]}"


def test_a_pos_storable_id_is_still_put_to_the_store(api_client, signed_in_pos):
    """NO LOCKOUT, proved by what the store was ASKED rather than by a status code — both answers
    are 404 here, so only the record of the filter can tell a shape refusal from a real lookup."""
    _Query.asked.clear()
    api_client.get("/api/v1/pos/sales/%s" % UNSTORABLE, params={"org_id": ORG},
                   headers=signed_in_pos)
    assert not any(v == UNSTORABLE for _c, v in _Query.asked), (
        "an id the column cannot hold was handed to the store anyway: %r" % (_Query.asked,))

    _Query.asked.clear()
    api_client.get("/api/v1/pos/sales/%s" % STORABLE, params={"org_id": ORG}, headers=signed_in_pos)
    assert any(v == STORABLE for _c, v in _Query.asked), (
        "a storable id was refused without ever asking the store — that is a lockout")


def test_the_pos_shape_check_runs_BEFORE_the_caller_is_resolved(api_client, signed_in_pos,
                                                                monkeypatch):
    """§CORE-77's trap: resolve the caller first and a §CORE-71 404 becomes a 500. Pinned by making
    the bound itself raise — an unstorable id must answer before anything reaches it."""
    def _boom(*a, **k):
        raise RuntimeError("the caller must not be resolved for an unstorable id")
    monkeypatch.setattr("app.modules.pos.router._caller_store_keyset", _boom, raising=False)
    r = api_client.get("/api/v1/pos/sales/%s" % UNSTORABLE, params={"org_id": ORG},
                       headers=signed_in_pos)
    assert r.status_code == 404, f"{r.status_code} {r.text[:200]}"


# ── recovery (index §CORE-102, access-probe run 353, 2026-12-18) ─────────────────────────────────
# Measured as the tenant ADMIN, the caller /recovery does not refuse at the door: every one of these
# answered `{"detail":"A system error occurred. Reference: …"}` for `123`, `abc` or a literal
# `{claim_id}`, while `00000000-0000-0000-0000-000000000099` answered an honest 404 "not found".
RECOVERY_BY_ID = [
    ("/api/v1/recovery/claims/%s", 404),
    ("/api/v1/recovery/claims/%s/document", 404),
]


@pytest.fixture
def signed_in_recovery(monkeypatch):
    """A signed-in admin of a tenant, pointed at a store that cannot be asked."""
    monkeypatch.setattr("app.modules.recovery.router.sb", lambda: _Store(), raising=False)
    return {"Authorization": TOKEN}


@pytest.mark.parametrize("template,expected", RECOVERY_BY_ID)
def test_a_recovery_by_id_read_answers_an_unstorable_id(api_client, signed_in_recovery,
                                                        template, expected):
    path = template.replace("%s", UNSTORABLE)
    r = api_client.get(path, params={"org_id": ORG}, headers=signed_in_recovery)
    assert r.status_code != 500, f"{path} still asked the store: {r.text[:200]}"
    assert r.status_code == expected, f"{path} -> {r.status_code} {r.text[:200]}"


def test_a_recovery_by_id_write_answers_an_unstorable_id(api_client, signed_in_recovery):
    """A by-id WRITE that crashes on an uncastable id is the same defect. The probe never sends it
    (read-only against production), so it was found by sweeping the module, not by measuring it."""
    r = api_client.patch("/api/v1/recovery/claims/%s" % UNSTORABLE, params={"org_id": ORG},
                         json={"status": "submitted"}, headers=signed_in_recovery)
    assert r.status_code == 404, f"{r.status_code} {r.text[:200]}"


def test_a_storable_recovery_claim_id_is_still_put_to_the_store(api_client, signed_in_recovery):
    """★ NO LOCKOUT ★, proved by what the store was ASKED — both answers are 404 here."""
    _Query.asked.clear()
    api_client.get("/api/v1/recovery/claims/%s" % UNSTORABLE, params={"org_id": ORG},
                   headers=signed_in_recovery)
    assert not any(v == UNSTORABLE for _c, v in _Query.asked), (
        "an id the column cannot hold was handed to the store anyway: %r" % (_Query.asked,))

    _Query.asked.clear()
    api_client.get("/api/v1/recovery/claims/%s" % STORABLE, params={"org_id": ORG},
                   headers=signed_in_recovery)
    assert any(v == STORABLE for _c, v in _Query.asked), (
        "a storable id was refused without ever asking the store — that is a lockout")


# ── the six modules access-probe run 355 measured (2026-12-20, index §CORE-105) ──────────────────
# Run 354's module-shaped question became a PLATFORM-shaped one: all 189 id-keyed GET operations
# were swept AS THE TENANT ADMIN — the caller no module refuses at the door — with an unstorable id,
# and ELEVEN answered a masked 500 in six modules that had never been wired. Each was confirmed the
# §CORE-71 shape by sending `00000000-0000-0000-0000-000000000099` to the same path and getting that
# route's own honest 404, which is also what proves each column is a `uuid` the sweep cannot type.
#
# The entry is the path and the status ITS OWN "nothing found" answer already uses, so the refusal
# stays indistinguishable from an unknown id and no status becomes an existence oracle.
RUN_355_BY_ID = [
    ("approvals", "/api/v1/approvals/%s", 404),
    ("asset", "/api/v1/asset/po/%s", 404),
    ("commcalc_prospect", "/api/v1/commcalc/prospects/%s/evaluation", 404),
    ("commcalc_prospect", "/api/v1/commcalc/prospects/%s/pl-trend", 404),
    ("commcalc_source", "/api/v1/commcalc/data-sources/%s/reports", 404),
    ("helpdesk_support", "/api/v1/helpdesk/support/cases/%s", 404),
    ("helpdesk_support", "/api/v1/helpdesk/support/fix-requests/%s", 404),
    ("remediation", "/api/v1/remediation/requests/%s", 404),
    ("storevisit", "/api/v1/storevisit/visits/%s", 404),
    ("storevisit", "/api/v1/storevisit/visits/%s/action", 404),
    ("storevisit", "/api/v1/storevisit/visits/%s/todos", 404),
]


@pytest.fixture
def signed_in_everywhere(monkeypatch, app_module):
    """A signed-in admin of a tenant — the caller these six modules do NOT refuse at the door —
    pointed at a store that behaves like Postgres. Every gate stands down so what is under test is
    the SHAPE question alone; reaching the store with an uncastable id is the defect."""
    from app.modules.approvals import router as approvals_router
    app_module.dependency_overrides[approvals_router._require_member] = lambda: None
    for target in (
        "app.modules.approvals.engine._sb",
        "app.modules.asset.purchase_orders.sb",
        "app.modules.remediation.router.sb",
        "app.modules.storevisit.router.sb",
    ):
        monkeypatch.setattr(target, lambda: _Store(), raising=False)
    monkeypatch.setattr("app.modules.commcalc.router.sb", lambda: _Store(), raising=False)
    monkeypatch.setattr("app.modules.helpdesk.router.db", lambda *a, **k: _Query(), raising=False)
    monkeypatch.setattr("app.modules.helpdesk.router._require_support",
                        lambda *a, **k: {"super_admin": True}, raising=False)
    monkeypatch.setattr("app.modules.helpdesk.router._require_module", lambda *a, **k: None,
                        raising=False)
    monkeypatch.setattr("app.modules.commcalc.router._require_import_admin", lambda *a, **k: None,
                        raising=False)
    monkeypatch.setattr("app.modules.commcalc.router.require_org", lambda *a, **k: None,
                        raising=False)
    monkeypatch.setattr("app.modules.storevisit.router._location_visible",
                        lambda a, o, rows: rows, raising=False)
    monkeypatch.setattr("app.modules.storeops.router._require_member", lambda *a, **k: None,
                        raising=False)
    monkeypatch.setattr("app.modules.storeops.router.scope_keyset", lambda *a, **k: None,
                        raising=False)
    yield {"Authorization": TOKEN}
    app_module.dependency_overrides.clear()


@pytest.mark.parametrize("module,template,expected", RUN_355_BY_ID)
def test_run_355_by_id_read_answers_an_unstorable_id(api_client, signed_in_everywhere,
                                                     module, template, expected):
    path = template.replace("%s", UNSTORABLE)
    r = api_client.get(path, params={"org_id": ORG}, headers=signed_in_everywhere)
    assert r.status_code != 500, f"{path} still asked the store: {r.text[:200]}"
    assert r.status_code == expected, f"{path} -> {r.status_code} {r.text[:200]}"


@pytest.mark.parametrize("module,template,expected", RUN_355_BY_ID)
def test_run_355_a_storable_id_is_still_put_to_the_store(api_client, signed_in_everywhere,
                                                         module, template, expected):
    """★ NO LOCKOUT ★, proved by what the store was ASKED rather than by a status code: both a
    shape refusal and a real miss answer the same way, so only the record of the filter tells them
    apart. A guard that stopped asking the store would take the screen away from its owners."""
    _Query.asked.clear()
    api_client.get(template.replace("%s", UNSTORABLE), params={"org_id": ORG},
                   headers=signed_in_everywhere)
    assert not any(v == UNSTORABLE for _c, v in _Query.asked), (
        "%s handed the store an id the column cannot hold: %r" % (template, _Query.asked))

    _Query.asked.clear()
    api_client.get(template.replace("%s", STORABLE), params={"org_id": ORG},
                   headers=signed_in_everywhere)
    assert any(v == STORABLE for _c, v in _Query.asked), (
        "%s refused a STORABLE id without asking the store — that is a lockout" % template)


# The by-id WRITES behind the same chokepoints. The probe never sends these (read-only against
# production, by construction), so they are found by sweeping the module rather than by measuring
# it — and a write that crashes on an uncastable id is the same gate failing to answer.
RUN_355_WRITES = [
    ("patch", "/api/v1/asset/po/%s", {"notes": "x"}, 404),
    ("post", "/api/v1/remediation/requests/%s/decision",
     {"decision": "approve", "token": "x"}, 404),
    ("patch", "/api/v1/storevisit/visits/%s", {"status": "submitted"}, 404),
]


@pytest.mark.parametrize("verb,template,body,expected", RUN_355_WRITES)
def test_run_355_by_id_write_answers_an_unstorable_id(api_client, signed_in_everywhere,
                                                      verb, template, body, expected):
    path = template.replace("%s", UNSTORABLE)
    r = getattr(api_client, verb)(path, params={"org_id": ORG}, json=body,
                                  headers=signed_in_everywhere)
    assert r.status_code != 500, f"{path} still asked the store: {r.text[:200]}"
    assert r.status_code == expected, f"{path} -> {r.status_code} {r.text[:200]}"
