"""Integration: a closed store takes no new closing and no new expense, and loses none of its past.

Index §CORE-94. OWNER DIRECTIVE 2026-12-16 — *close two stores, keep tracking their commission,
without expenses or schedule.*

Real routing, the real router bodies, the real one homes, over the in-memory database double, with
conftest blocking every outbound socket. There is no staging Supabase, so "integration" here means
the app, not a real database (docs/TESTING.md).

WHAT ONLY THE WIRING CAN PROVE, and so is here rather than in the DB-free proof:

  · the WRITE endpoints ask at all — the unit proof can only show the home answers when handed an
    index; these show the handlers build one and refuse on it, which is the control. Hiding the
    option in the picker would leave the POST reachable without it ("never trust the frontend");
  · the refusal is the HOME's sentence, carried through the refusal registry rather than retyped;
  · ★ the option list STAMPS and never FILTERS ★ — fifteen report screens read it to filter past
    periods, so dropping a closed store would take its money off those reports (the §ACCOUNT-04
    mistake from the other direction);
  · an OPEN store at the same tenant is unaffected — the positive control, without which a refusal
    for everything would pass just as well;
  · ★ EVERY TENANT ★ (owner directive 2026-10-30): the SAME store code, closed for one org and open
    for another, is refused for one and accepted for the other.
"""
import pytest

ORG_HOUSE = "00000000-0000-0000-0000-000000000001"     # Cellfonz R Us
ORG_NYL = "ba084e25-adcf-4d4d-9cc5-d3728775513f"       # NY LOGISTICS

DAY = "2026-12-16"
ROW = "/api/v1/closing/row"
EXPENSE = "/api/v1/closing/expense"
STORES = "/api/v1/closing/stores"

CLOSED = "B-103"       # the owner closed it on 2026-12-16
OPEN = "B-1115"


def _store(org, code, active):
    return {"id": f"{org[:4]}-{code}", "org_id": org, "store_code": code,
            "address": f"{code} Main St", "market": "LI", "is_active": active}


@pytest.fixture
def wired(monkeypatch, fake_supabase, api_client):
    monkeypatch.setattr("app.modules.closing.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("storeops.stores", [
        _store(ORG_HOUSE, CLOSED, False),      # closed for the house org
        _store(ORG_HOUSE, OPEN, True),
        _store(ORG_NYL, CLOSED, True),         # the SAME CODE, open for another tenant
    ])
    fake_supabase.seed("commcalc.store_mapping", [
        {"org_id": ORG_HOUSE, "store_code": CLOSED, "store_address": "103 Fulton Ave",
         "salesforce_id": "SF-103"},
        {"org_id": ORG_HOUSE, "store_code": OPEN, "store_address": "1115 Liberty Ave",
         "salesforce_id": "SF-1115"},
    ])
    for t in ("commcalc.store_aliases", "commcalc.daily_closing", "commcalc.closing_expense",
              "commcalc.closing_attempt", "commcalc.closing_expense_category",
              "storeops.tenants", "storeops.employees"):
        fake_supabase.seed(t, [])
    return api_client


def _submit(client, org, code):
    return client.post(f"{ROW}?org_id={org}", json={
        "close_date": DAY, "store_code": code, "store_name": code,
        "employee_name": "A Rep", "acc_sale": 0})


def _expense(client, org, code):
    return client.post(f"{EXPENSE}?org_id={org}", json={
        "close_date": DAY, "store_code": code, "amount": 25.0,
        "description": "Cleaning", "category_id": None})


class TestTheWriteIsRefused:
    def test_a_closing_for_a_closed_store_is_refused(self, wired):
        r = _submit(wired, ORG_HOUSE, CLOSED)
        assert r.status_code == 409, r.text
        body = r.text.lower()
        assert "closed" in body, body
        assert "reopen" in body, "the refusal names the way out, never a bare code"
        assert "commission" in body, \
            "a submitter must not read this as 'the store is gone' — the directive is the opposite"

    def test_an_expense_for_a_closed_store_is_refused(self, wired):
        r = _expense(wired, ORG_HOUSE, CLOSED)
        assert r.status_code == 409, r.text
        assert "closed" in r.text.lower()

    def test_the_closed_store_is_refused_before_the_line_is_even_checked(self, wired):
        """No category can help a closed store, so the submitter hears the real reason, not a
        complaint about the form."""
        r = _expense(wired, ORG_HOUSE, CLOSED)
        assert r.status_code == 409
        assert "category" not in r.text.lower(), r.text


class TestTheOpenStoreIsUnaffected:
    """The positive control: a gate that refused everything would pass the tests above."""

    def test_an_open_store_still_takes_an_expense(self, wired):
        r = _expense(wired, ORG_HOUSE, OPEN)
        assert r.status_code != 409, r.text

    def test_an_open_store_is_not_refused_for_being_closed(self, wired):
        r = _submit(wired, ORG_HOUSE, OPEN)
        assert "closed" not in r.text.lower() or r.status_code != 409, r.text


class TestEveryTenant:
    """Owner directive 2026-10-30. The SAME code, closed for one org and open for another."""

    def test_another_tenants_store_with_the_same_code_is_not_refused(self, wired):
        r = _expense(wired, ORG_NYL, CLOSED)
        assert r.status_code != 409, \
            "one org's closure must never refuse another org's store of the same code"


class TestTheOptionListStampsAndNeverFilters:
    def test_a_closed_store_is_still_an_option(self, wired):
        r = wired.get(f"{STORES}?org_id={ORG_HOUSE}")
        assert r.status_code == 200, r.text
        codes = [o.get("store_code") for o in r.json()]
        assert CLOSED in codes, \
            "removing the option would take this store's past money off fifteen report screens"

    def test_every_option_says_what_its_state_is(self, wired):
        r = wired.get(f"{STORES}?org_id={ORG_HOUSE}")
        opts = {o.get("store_code"): o for o in r.json()}
        assert opts[CLOSED]["is_active"] is False
        assert opts[OPEN]["is_active"] is True

    def test_another_tenant_reads_its_own_state_for_the_same_code(self, wired):
        r = wired.get(f"{STORES}?org_id={ORG_NYL}")
        opts = {o.get("store_code"): o for o in r.json()}
        assert opts[CLOSED]["is_active"] is True
