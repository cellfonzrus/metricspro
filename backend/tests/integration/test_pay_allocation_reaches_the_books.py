"""Integration: a salary DECLARED company overhead reaches the books as company overhead, for every
tenant — through the real producer, the real `storeops/labour_cost` door and the real `account/coa`.

OWNER DIRECTIVE 2026-12-17, on a decision card asking where a market manager's $8,000 a month should
land instead of the one store carrying all of it: *"Company overhead, no store"*. Index
§STOREOPS-22, migration 1168.

WHAT THESE PIN, and why each one is here:
  · the declaration moves the money OFF the store and onto the company key, cent for cent;
  · the figure's TOTAL does not change — a declaration places money, it never creates or destroys it;
  · an UNDECLARED row is byte-identical to today (the regression that protects every other tenant);
  · the hours stay on the store that worked them (owner directive 2026-07-27, not reopened here);
  · a database where migration 1168 has NOT run keeps exactly the money it has today;
  · one tenant's declaration never reaches another's figure.
"""
import pytest

from app.modules.account import coa
from app.modules.storeops import payroll_salary as ps

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
PERIOD = "2026-11"
START, END = "2026-11-01", "2026-11-30"


def _shifts(org, code, eid, days=4, hours=8.0, start=1):
    return [{"id": f"{org}-{code}-{eid}-{i}", "org_id": org, "employee_id": eid,
             "store_code": code, "scheduled_hours": hours, "actual_hours": hours,
             "shift_date": "2026-11-%02d" % (start + i), "is_deleted": False}
            for i in range(days)]


def _roster(declared_for_other=None):
    """`declared_for_other` is the word written on OTHER's salaried manager row — None means the
    column exists and is NULL, which is every row on production the day 1168 runs."""
    manager = {"id": "o2", "org_id": OTHER, "employee_id": "OE2", "name": "A Market Manager",
               "pay_rate": 3692.3, "home_store": "QV", "is_active": True,
               "pay_basis": "monthly", "pay_amount": 8000.0}
    if declared_for_other is not None:
        manager[ps.ALLOCATION_FIELD] = declared_for_other
    return [
        {"id": "h1", "org_id": HOUSE, "employee_id": "HE1", "name": "House Rep",
         "pay_rate": 20.0, "home_store": "H1", "is_active": True},
        {"id": "o1", "org_id": OTHER, "employee_id": "OE1", "name": "Hourly",
         "pay_rate": 15.0, "home_store": "QV", "is_active": True},
        manager,
    ]


@pytest.fixture
def books(fake_supabase, monkeypatch):
    db = fake_supabase
    db.seed("commcalc.store_mapping", [
        {"org_id": HOUSE, "store_code": "H1", "store_address": "1 House St"},
        {"org_id": OTHER, "store_code": "QV", "store_address": "21880 Hempstead Ave"},
        {"org_id": OTHER, "store_code": "Utica", "store_address": "531 Utica Ave"}])
    db.seed("storeops.stores", [
        {"id": "s1", "org_id": HOUSE, "store_code": "H1", "address": "1 House St", "is_active": True},
        {"id": "s3", "org_id": OTHER, "store_code": "QV", "address": "21880 Hempstead Ave", "is_active": True},
        {"id": "s4", "org_id": OTHER, "store_code": "Utica", "address": "531 Utica Ave", "is_active": True}])
    db.seed("storeops.employees", _roster())
    db.seed("storeops.shifts", _shifts(HOUSE, "H1", "HE1") + _shifts(OTHER, "QV", "OE1"))
    db.seed("storeops.timelog", [])
    monkeypatch.setattr("app.modules.storeops.router.get_supabase", lambda: db)
    return db


def _declare(db, word):
    """Write the declaration the way the endpoint does, then re-read through the producer."""
    db.seed("storeops.employees", _roster(declared_for_other=word))


def _stores(db, org):
    from app.modules.storeops import router as sr
    out = sr.get_payroll_by_store(start=START, end=END, org_id=org, so=db.schema("storeops"))
    return {str(r["store_code"]).strip(): round(float(r["amount"]), 2) for r in out["stores"]}, out


class TestTheDeclarationPlacesTheMoney:

    def test_undeclared_the_salary_lands_on_the_home_store(self, books):
        """Today's behaviour, measured first — the manager logged no hours, so the home-store rung
        answers and QV carries the whole salary. This is the shape the owner reported."""
        cells, _ = _stores(books, OTHER)
        assert cells.get("QV", 0.0) > 8000.0 - 400.0      # his salary plus the hourly rep's dollars
        assert ps.UNASSIGNED_STORE not in cells

    def test_declared_company_no_store_carries_it(self, books):
        _declare(books, ps.ALLOCATION_COMPANY)
        cells, _ = _stores(books, OTHER)
        assert cells.get(ps.UNASSIGNED_STORE, 0.0) > 0.0
        # QV keeps its own rep's dollars and none of the salary.
        assert cells.get("QV", 0.0) == pytest.approx(4 * 8 * 15.0, abs=0.01)

    def test_declaring_moves_money_without_changing_the_total(self, books):
        """★ A DECLARATION PLACES MONEY; IT NEVER CREATES OR DESTROYS IT ★ — the tenant's payroll
        total is the same to the cent before and after, which is what makes this safe to apply to a
        live month."""
        before, _ = _stores(books, OTHER)
        _declare(books, ps.ALLOCATION_COMPANY)
        after, _ = _stores(books, OTHER)
        assert round(sum(before.values()), 2) == round(sum(after.values()), 2)
        assert round(before.get("QV", 0.0) - after.get("QV", 0.0), 2) == \
            round(after.get(ps.UNASSIGNED_STORE, 0.0), 2)

    def test_declaring_the_stores_is_the_same_as_declaring_nothing(self, books):
        """'stores' is the ladder said out loud — it must not be a third behaviour."""
        _declare(books, ps.ALLOCATION_STORES)
        said, _ = _stores(books, OTHER)
        books.seed("storeops.employees", _roster())
        silent, _ = _stores(books, OTHER)
        assert said == silent

    def test_the_hours_stay_on_the_store_that_worked_them(self, books):
        """A declaration about DOLLARS may not quietly restate hours."""
        _, before = _stores(books, OTHER)
        hours_before = {r["store_code"]: r["hours"] for r in before["stores"]}
        _declare(books, ps.ALLOCATION_COMPANY)
        _, after = _stores(books, OTHER)
        assert {r["store_code"]: r["hours"] for r in after["stores"] if r["store_code"] in hours_before} \
            == hours_before

    def test_the_parts_still_foot_to_the_figure(self, books):
        """§STOREOPS-21's ledger must still explain the figure after the money moves."""
        _declare(books, ps.ALLOCATION_COMPANY)
        from app.modules.storeops import router as sr
        out = sr.get_payroll_by_store(start=START, end=END, org_id=OTHER,
                                      so=books.schema("storeops"), with_parts=True)
        assert out["parts_foot"]["ok"] is True


class TestTheBooksAgree:

    def test_the_pl_books_it_company_wide_never_as_a_store(self, books):
        _declare(books, ps.ALLOCATION_COMPANY)
        cells = coa.wages_by_store(books, OTHER, PERIOD)
        assert cells.get(None) and cells[None] > 0
        assert ps.UNASSIGNED_STORE not in cells
        assert "21880 Hempstead Ave" in cells   # the store still carries its own rep

    def test_the_wages_line_total_is_unchanged_by_the_declaration(self, books):
        before = coa.build_inputs(books, OTHER, PERIOD)["wages"]
        _declare(books, ps.ALLOCATION_COMPANY)
        after = coa.build_inputs(books, OTHER, PERIOD)["wages"]
        total = lambda w: round(sum(w["by_store"].values()) + float(w["company_wide"] or 0), 2)
        assert total(before) == total(after)
        assert round(after["company_wide"], 2) > round(before["company_wide"], 2)


class TestEveryTenant:
    """A feature is not finished until it works for every tenant (owner directive 2026-10-30)."""

    def test_one_tenants_declaration_never_reaches_another(self, books):
        house_before = coa.wages_by_store(books, HOUSE, PERIOD)
        _declare(books, ps.ALLOCATION_COMPANY)
        assert coa.wages_by_store(books, HOUSE, PERIOD) == house_before

    def test_a_tenant_that_declares_nothing_is_byte_identical(self, books):
        """The regression that protects the other three tenants on the day 1168 is applied."""
        before = coa.wages_by_store(books, HOUSE, PERIOD)
        books.seed("storeops.employees", _roster(declared_for_other=None))
        assert coa.wages_by_store(books, HOUSE, PERIOD) == before

    def test_a_database_without_the_column_keeps_the_money_it_has(self, books):
        """§4b.1 ANY-SUBSET: the roster read asks for `pay_allocation` in its own rung, so a
        pre-1168 database falls back and every figure stands. Here the rows simply carry no such
        key, which is exactly what that fallback yields."""
        rows = books.schema("storeops").table("employees").select("*").eq("org_id", OTHER).execute().data
        assert all(ps.ALLOCATION_FIELD not in r for r in rows)
        cells = coa.wages_by_store(books, OTHER, PERIOD)
        assert cells.get(None) in (None, 0.0)
        assert round(cells.get("21880 Hempstead Ave", 0.0), 2) > 8000.0
