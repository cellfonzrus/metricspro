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


ID_COLUMNS = ("id", "channel_id", "message_id", "task_id")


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
