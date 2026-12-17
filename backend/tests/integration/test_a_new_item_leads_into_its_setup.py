"""Integration (§CORE-100): `GET /core/item-setup` through the REAL app.

The unit proof pins the registry's decisions. This pins what a REAL request does with them:

  · an anonymous caller is refused — the shape of a company's setup is not public;
  · the tenant comes from the CALLER'S OWN membership, never from the query string, so another
    company's item id is simply not found;
  · every read the handler makes carries `eq(org_id, …)`, proved from what the store was ASKED
    rather than from the status code, because a leak answers 200 too;
  · only the columns the declared steps need are selected — a `select *` here is how a pay rate or
    a sealed credential reaches a screen that must not show one;
  · TWO TENANTS, each with its own shape, each getting its own answer, and neither able to see the
    other's (the owner's 2026-10-30 rule).
"""
import pytest

ORG_A = "ba084e25-adcf-4d4d-9cc5-d3728775513f"
ORG_B = "f4f1c16e-2acf-4221-854a-c29a605754a7"

# What each tenant's rows look like. Deliberately DIFFERENT shapes: tenant A's store is finished,
# tenant B's is a code and nothing else — the state every store is in the second it is added.
ROWS = {
    (ORG_A, "storeops", "stores"): [{"store_code": "A-1", "market": "NYC", "monthly_target": 2500}],
    (ORG_A, "commcalc", "store_mapping"): [{"id": "m1", "store_code": "A-1"}],
    (ORG_A, "storeops", "employees"): [{"id": 1, "home_store": "A-1"}],
    (ORG_B, "storeops", "stores"): [{"store_code": "B-1", "market": "", "monthly_target": 0}],
    (ORG_B, "commcalc", "store_mapping"): [],
    (ORG_B, "storeops", "employees"): [],
}


class _Query:
    """Records what it was asked and answers from ROWS. Every filter is remembered, so the test can
    prove the org filter was applied instead of trusting that it was."""

    asked: list = []          # (schema, table, selected, filters) for every read the app made

    def __init__(self, schema, table):
        self.schema_name, self.table_name = schema, table
        self.selected, self.filters, self.counting = "", [], False

    def select(self, cols="", **kw):
        self.selected = cols
        self.counting = kw.get("count") == "exact"
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def __getattr__(self, _name):
        return lambda *a, **k: self

    def _rows(self):
        org = dict(self.filters).get("org_id")
        rows = ROWS.get((org, self.schema_name, self.table_name), [])
        out = []
        for r in rows:
            if all(str(r.get(c)) == str(v) for c, v in self.filters if c != "org_id"):
                out.append(r)
        return out

    def execute(self):
        from types import SimpleNamespace
        rows = self._rows()
        _Query.asked.append((self.schema_name, self.table_name, self.selected,
                             tuple(self.filters)))
        return SimpleNamespace(data=rows, count=len(rows))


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


# The token names the tenant, so ONE patched resolver can serve two signed-in companies inside one
# test — which is what proving "one tenant's answer is never the other's" actually requires.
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
    """Both companies signed in at once, each with its own headers."""
    _patch(monkeypatch)
    return {"a": {"Authorization": "Bearer A"}, "b": {"Authorization": "Bearer B"}}


@pytest.fixture
def as_a(both):
    return both["a"]


@pytest.fixture
def as_b(both):
    _Query.asked.clear()
    return both["b"]


# ── the gate ──────────────────────────────────────────────────────────────────────────────────────
def test_an_anonymous_caller_is_refused(api_client, monkeypatch):
    _patch(monkeypatch)
    r = api_client.get("/api/v1/core/item-setup?kind=store&item_id=A-1")
    assert r.status_code == 401


def test_a_login_with_no_company_is_refused(api_client, monkeypatch):
    _patch(monkeypatch, caller=False)
    monkeypatch.setattr("app.modules.core.router._resolve_caller", lambda *a, **k: None,
                        raising=False)
    r = api_client.get("/api/v1/core/item-setup?kind=store&item_id=A-1",
                       headers={"Authorization": "Bearer A"})
    assert r.status_code == 403


def test_nobody_but_a_super_admin_may_name_another_companys_org(api_client, as_a):
    r = api_client.get(f"/api/v1/core/item-setup?kind=store&item_id=B-1&org_id={ORG_B}", headers=as_a)
    assert r.status_code == 403


# ── the answer ────────────────────────────────────────────────────────────────────────────────────
def test_a_finished_store_reads_as_finished(api_client, as_a):
    r = api_client.get("/api/v1/core/item-setup?kind=store&item_id=A-1", headers=as_a)
    assert r.status_code == 200, r.text
    body = r.json()
    rows = {s["key"]: s for s in body["steps"]}
    assert rows["market"]["status"] == "done"
    assert rows["door"]["status"] == "done"
    assert rows["people"]["status"] == "done"
    assert body["complete"] is True
    assert body["item_label"] == "A-1"


def test_a_brand_new_store_says_every_thing_it_is_missing(api_client, as_b):
    """The state every store is in the second it is added — and the sentence the owner's add-points
    never used to say."""
    r = api_client.get("/api/v1/core/item-setup?kind=store&item_id=B-1", headers=as_b)
    assert r.status_code == 200, r.text
    body = r.json()
    rows = {s["key"]: s for s in body["steps"]}
    assert rows["market"]["status"] == "needs_input"
    assert rows["door"]["status"] == "needs_input"
    assert rows["people"]["status"] == "needs_input"
    assert body["complete"] is False
    assert body["resume"] == "market"
    for key in ("market", "door", "people"):
        assert rows[key]["needs_input"], f"{key} is open and names nothing"
        assert rows[key]["screen"], f"{key} is open and offers nowhere to close it"


def test_one_tenants_answer_is_never_the_others(api_client, both):
    """Both tenants have a store, with opposite shapes. Neither may be answered with the other's."""
    as_a, as_b = both["a"], both["b"]
    mine = api_client.get("/api/v1/core/item-setup?kind=store&item_id=A-1", headers=as_a).json()
    assert mine["complete"] is True
    # The same id read as the OTHER tenant is not found — the read is org-scoped, so this is the
    # truth rather than a refusal that would confirm the row exists.
    theirs = api_client.get("/api/v1/core/item-setup?kind=store&item_id=A-1", headers=as_b)
    assert theirs.status_code == 404


def test_an_item_that_is_not_this_tenants_is_not_found(api_client, as_a):
    r = api_client.get("/api/v1/core/item-setup?kind=store&item_id=B-1", headers=as_a)
    assert r.status_code == 404


def test_an_unregistered_kind_and_a_missing_id_are_each_refused(api_client, as_a):
    assert api_client.get("/api/v1/core/item-setup?kind=nope&item_id=A-1",
                          headers=as_a).status_code == 404
    assert api_client.get("/api/v1/core/item-setup?kind=store&item_id=",
                          headers=as_a).status_code == 400


def test_with_no_kind_it_answers_the_registry_and_carries_no_tenant_data(api_client, as_a):
    r = api_client.get("/api/v1/core/item-setup", headers=as_a)
    assert r.status_code == 200
    keys = [k["kind"] for k in r.json()["kinds"]]
    for want in ("store", "employee", "kpi_metric", "email_import"):
        assert want in keys
    assert not _Query.asked[1:], "the registry read tenant rows it did not need"


# ── what the store was actually asked ─────────────────────────────────────────────────────────────
def test_every_read_is_org_scoped(api_client, as_b):
    api_client.get("/api/v1/core/item-setup?kind=store&item_id=B-1", headers=as_b)
    assert _Query.asked, "the handler read nothing at all"
    for schema, table, _sel, filters in _Query.asked:
        assert ("org_id", ORG_B) in filters, f"{schema}.{table} was read without an org filter"


def test_only_the_columns_the_steps_need_are_selected(api_client, as_a):
    """No `select *`. A wide read here is how a sealed credential or a pay rate reaches a panel."""
    api_client.get("/api/v1/core/item-setup?kind=store&item_id=A-1", headers=as_a)
    own = [a for a in _Query.asked if a[1] == "stores"]
    assert own, "the item's own row was never read"
    cols = set(own[0][2].split(","))
    assert cols == {"store_code", "market", "monthly_target"}, cols
    assert "*" not in own[0][2]


def test_a_read_that_fails_leaves_the_step_open_and_never_done(api_client, as_b, monkeypatch):
    """A count that could not be taken must not retire a setup step. The relation is made to raise;
    the step must still read as open."""
    real = _Query.execute

    def boom(self):
        if self.table_name == "store_mapping":
            raise RuntimeError("relation is not exposed to the API")
        return real(self)

    monkeypatch.setattr(_Query, "execute", boom, raising=False)
    r = api_client.get("/api/v1/core/item-setup?kind=store&item_id=B-1", headers=as_b)
    assert r.status_code == 200, r.text
    rows = {s["key"]: s for s in r.json()["steps"]}
    assert rows["door"]["status"] == "needs_input"
    assert r.json()["complete"] is False


def test_a_workflow_backed_kind_hands_over_to_the_guided_flow(api_client, monkeypatch):
    """An employee's steps are the guided flow's own, and the board opens ON that employee."""
    _patch(monkeypatch)
    headers = {"Authorization": "Bearer A"}
    ROWS[(ORG_A, "storeops", "employees")] = [{"employee_id": "E42", "name": "A Person"}]
    try:
        r = api_client.get("/api/v1/core/item-setup?kind=employee&item_id=E42", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["workflow"] == "employee_setup"
        assert "E42" in body["board"]
        assert body["item_label"] == "A Person"
        assert body["steps"], "a workflow-backed kind answered with no steps"
    finally:
        ROWS[(ORG_A, "storeops", "employees")] = [{"id": 1, "home_store": "A-1"}]
