"""Integration (§CORE-99.2): `GET /core/item-setup?kind=email_mailbox` through the REAL app.

The unit proof pins the registry's decisions about a mailbox. This pins what a REAL request does:

  · an anonymous caller is refused — how a company fetches its reports is not public;
  · the tenant comes from the CALLER'S OWN membership, so another company's mailbox, even named by
    its exact account key, is simply not found (a 404 that is the truth, not a refusal that
    confirms the row exists);
  · **the password column is never selected.** That is the whole reason this file exists beside the
    unit proof: the registry can only promise which columns it NAMES, and the guarantee that the
    handler asks for nothing wider is a fact about the read, provable only from what the store was
    asked. A mailbox row holds a mail password and an archive password;
  · TWO TENANTS, each with its own mailbox in its own state, each getting its own answer, and
    neither able to see the other's (the owner's 2026-10-30 rule).
"""
import pytest

ORG_A = "ba084e25-adcf-4d4d-9cc5-d3728775513f"
ORG_B = "f4f1c16e-2acf-4221-854a-c29a605754a7"

# Deliberately different shapes. A's mailbox is working. B's is the state the one saved on
# 2027-01-02 was actually in: server right, rules entered, switched OFF, never run. Both rows carry
# the secret columns, so a handler that selected them would be caught rather than trusted.
ROWS = {
    (ORG_A, "commcalc", "email_sweep_config"): [{
        "account": "reports", "label": "Carrier reports", "imap_host": "imap.example.net",
        "enabled": True, "last_run_at": "2027-01-02T12:00:00+00:00",
        "patterns": [{"pattern": "*Report*", "upload_type": "daily_sales"}],
        "password": "SECRET-A", "archive_password": "ZIP-A",
    }],
    (ORG_B, "commcalc", "email_sweep_config"): [{
        "account": "reports", "label": "Master agent reporting", "imap_host": "imap.example.net",
        "enabled": False, "last_run_at": None,
        "patterns": [{"pattern": "*Statement*", "upload_type": "daily_sales"},
                     {"pattern": "", "upload_type": "inventory_aging"}],
        "password": "SECRET-B", "archive_password": "ZIP-B",
    }],
}

SECRETS = ("SECRET-A", "SECRET-B", "ZIP-A", "ZIP-B")


class _Query:
    """Records what it was asked and answers from ROWS, so the test proves the filter and the
    column list instead of trusting them — a leak answers 200 too."""

    asked: list = []

    def __init__(self, schema, table):
        self.schema_name, self.table_name = schema, table
        self.selected, self.filters = "", []

    def select(self, cols="", **_kw):
        self.selected = cols
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def __getattr__(self, _name):
        return lambda *a, **k: self

    def execute(self):
        from types import SimpleNamespace
        org = dict(self.filters).get("org_id")
        rows = [r for r in ROWS.get((org, self.schema_name, self.table_name), [])
                if all(str(r.get(c)) == str(v) for c, v in self.filters if c != "org_id")]
        # Answer only the columns that were asked for — exactly as PostgREST does. A handler that
        # forgot to narrow its select would then be the only way a secret could appear.
        want = [c.strip() for c in (self.selected or "").split(",") if c.strip()]
        out = [{k: v for k, v in r.items() if k in want} if want else dict(r) for r in rows]
        _Query.asked.append((self.schema_name, self.table_name, self.selected,
                             tuple(self.filters)))
        return SimpleNamespace(data=out, count=len(out))


class _Store:
    def __init__(self):
        self._schema = "public"

    def schema(self, name):
        s = _Store()
        s._schema = name
        return s

    def table(self, name):
        return _Query(self._schema, name)

    def __getattr__(self, _name):
        return lambda *a, **k: self


TOKENS = {"Bearer A": ORG_A, "Bearer B": ORG_B}


def _patch(monkeypatch, *, caller=True):
    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda a: ("uid-" + str(a)) if str(a or "").strip() else None, raising=False)
    monkeypatch.setattr("app.modules.core.router.sb", lambda: _Store(), raising=False)
    if caller:
        monkeypatch.setattr(
            "app.modules.core.router._resolve_caller",
            lambda _c, uid, active=None: (
                {"org_id": TOKENS[str(uid).replace("uid-", "")], "role": "admin",
                 "super_admin": False}
                if str(uid).replace("uid-", "") in TOKENS else None),
            raising=False)
    _Query.asked.clear()


@pytest.fixture
def both(monkeypatch):
    _patch(monkeypatch)
    return {"a": {"Authorization": "Bearer A"}, "b": {"Authorization": "Bearer B"}}


@pytest.fixture
def as_a(both):
    return both["a"]


@pytest.fixture
def as_b(both):
    _Query.asked.clear()
    return both["b"]


URL = "/api/v1/core/item-setup?kind=email_mailbox&item_id=reports"


# ── the gate ─────────────────────────────────────────────────────────────────────────────────────
def test_an_anonymous_caller_is_refused(api_client, monkeypatch):
    _patch(monkeypatch)
    assert api_client.get(URL).status_code == 401


def test_a_login_with_no_company_is_refused(api_client, monkeypatch):
    _patch(monkeypatch, caller=False)
    monkeypatch.setattr("app.modules.core.router._resolve_caller", lambda *a, **k: None,
                        raising=False)
    assert api_client.get(URL, headers={"Authorization": "Bearer A"}).status_code == 403


def test_a_mailbox_without_an_account_is_refused_rather_than_answered_for_the_kind(api_client, as_a):
    r = api_client.get("/api/v1/core/item-setup?kind=email_mailbox", headers=as_a)
    assert r.status_code == 400


# ── the answer ───────────────────────────────────────────────────────────────────────────────────
def test_a_working_mailbox_reads_as_finished(api_client, as_a):
    r = api_client.get(URL, headers=as_a)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["complete"] is True
    assert body["item_label"] == "Carrier reports"
    assert {s["key"] for s in body["steps"]} == {"server", "rules", "enabled", "first_run"}


def test_the_mailbox_that_was_saved_switched_off_says_so_and_says_where_to_go(api_client, as_b):
    r = api_client.get(URL, headers=as_b)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["complete"] is False
    assert body["resume"] == "enabled"
    rows = {s["key"]: s for s in body["steps"]}
    assert rows["server"]["status"] == "done"
    assert rows["rules"]["status"] == "done", "one complete rule beside a half-written one counts"
    assert rows["enabled"]["status"] != "done"
    assert rows["first_run"]["status"] != "done"
    assert "switched off" in " ".join(rows["enabled"]["needs_input"]).lower()
    assert rows["enabled"]["action"] == "/commcalc/email-imports"


# ── the read itself ──────────────────────────────────────────────────────────────────────────────
def test_no_password_column_is_ever_selected(api_client, as_a):
    r = api_client.get(URL, headers=as_a)
    assert r.status_code == 200
    reads = [a for a in _Query.asked if a[1] == "email_sweep_config"]
    assert reads, "the handler did read the mailbox"
    for _schema, _table, selected, _filters in reads:
        assert selected and selected != "*", f"a wide select reached a mailbox row: {selected!r}"
        assert "password" not in selected, selected


def test_no_secret_reaches_the_response_body(api_client, as_a):
    body = api_client.get(URL, headers=as_a).text
    for secret in SECRETS:
        assert secret not in body


def test_every_read_is_org_scoped(api_client, as_b):
    assert api_client.get(URL, headers=as_b).status_code == 200
    reads = [a for a in _Query.asked if a[1] == "email_sweep_config"]
    assert reads
    for _schema, _table, _selected, filters in reads:
        assert dict(filters).get("org_id") == ORG_B, filters


# ── two tenants, one account key, two answers (the 2026-10-30 rule) ──────────────────────────────
def test_one_tenants_mailbox_is_never_the_others_even_under_the_same_account_name(
        api_client, both):
    a = api_client.get(URL, headers=both["a"]).json()
    b = api_client.get(URL, headers=both["b"]).json()
    assert a["item_label"] == "Carrier reports"
    assert b["item_label"] == "Master agent reporting"
    assert a["complete"] is True and b["complete"] is False


def test_a_mailbox_nobody_has_is_not_found_rather_than_reported_as_unfinished(api_client, as_a):
    r = api_client.get("/api/v1/core/item-setup?kind=email_mailbox&item_id=not-a-mailbox",
                       headers=as_a)
    assert r.status_code == 404
