"""INTEGRATION: the Gross Profit report and the P&L read ONE labour vocabulary.

Owner, 2026-12-08, of the Month Review's figures: *"the expenses on p&l are not the same on gross
profit module, check all the numbers as the source has to be the same for all and the correspeonding
reprots shoudl also reflec the same numbers no matter how e loook at them"*, and the next day the
ruling that settles it: *"Expenses carry over month over month and the payroll should be at actual so
there is no need to renter the expenses. The gross profit report should read the same way the other
reports read to be on the same page"*.

THE DEFECT, measured against production (Cellfonz R Us, September 2026). The GP path read the RAW
columns `commcalc.account_config.payroll_expense_names` / `labour_commission_expense_names`, while
`coa._account_config` reads the RESOLVED vocabulary from the one home
(`commcalc/labour_vocabulary.resolve`), which supplies the HOUSE names when a tenant has declared
none. Cellfonz has declared none, so:

  · the P&L got `commission_names = ['Employee Commission']` and SUPPRESSED the typed commission
    rows in favour of the `rep_commissions` ledger — the owner's 2026-09-08 ruling;
  · the GP report got `[]`, reported `labour_double_booked: not_configured`, and let all
    **$16,446.01** of typed `Employee Commission` book on top of the ledger's own $10,370.06.

That is the whole of September's $13,069.64 expense gap, less the $3,161.02 of chargebacks the P&L
carries in operating expenses and this report shows in its own column, and less the one $215.35 row
the plan rightly keeps (a store with no rep pay to replace it).

THE CLASS: a registry whose callers do not dereference it is not a fix (§19.18) — and the existing
lock could not see this one, because it forbids a second LITERAL LIST of the names, not a second RAW
READ of the column the one home exists to resolve.

    python3 -m pytest tests/integration/test_gp_reads_the_resolved_labour_vocabulary.py -q
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
PERIOD = "October 2026"
PV = ["October 2026", "2026-10"]

# The tenant's own words for the two labour rows, as the live sheets spell them. Declared NOWHERE in
# `account_config` here — which is the live shape on every tenant, and the whole point.
SALARY_ROW = "Employee Salaries"
COMMISSION_ROW = "Employee Commission"


@pytest.fixture
def books(fake_supabase):
    """Two tenants, each with one store, each carrying a typed commission row AND rep pay for the
    same store-month — the shape where the same labour can book twice."""
    db = fake_supabase
    db.seed("storeops.stores", [
        {"id": "s1", "org_id": HOUSE, "store_code": "B-1", "store_address": "1 House St",
         "address": "1 House St", "is_active": True},
        {"id": "s2", "org_id": OTHER, "store_code": "L-1", "store_address": "2 Other Ave",
         "address": "2 Other Ave", "is_active": True}])
    db.seed("commcalc.store_mapping", [
        {"id": "m1", "org_id": HOUSE, "store_code": "B-1", "store_address": "1 House St",
         "is_active": True},
        {"id": "m2", "org_id": OTHER, "store_code": "L-1", "store_address": "2 Other Ave",
         "is_active": True}])
    db.seed("commcalc.store_expenses", [
        {"id": "x1", "org_id": HOUSE, "period": PERIOD, "store_code": "B-1",
         "expense_name": "Rent / Lease", "expense_type": "Fixed", "amount": 3000.00,
         "source_key": None},
        {"id": "x2", "org_id": HOUSE, "period": PERIOD, "store_code": "B-1",
         "expense_name": COMMISSION_ROW, "expense_type": "Variable", "amount": 900.00,
         "source_key": None},
        {"id": "x3", "org_id": OTHER, "period": PERIOD, "store_code": "L-1",
         "expense_name": COMMISSION_ROW, "expense_type": "Variable", "amount": 500.00,
         "source_key": None}])
    # THE AUTHORITATIVE ROUTE for the same dollars (owner 2026-09-08). `rep_pay` is deducted from
    # each store row on its own, so the typed row above is that labour a second time.
    # The columns the GP path really selects (`store,total_payout,epay_salesperson,storeops_name`),
    # keyed by the store ADDRESS the feed spells — a row keyed by `store_code` would read as no rep
    # pay at all, and the suppression would correctly decline to remove a cost with no replacement.
    db.seed("commcalc.rep_commissions", [
        {"id": "r1", "org_id": HOUSE, "period": PERIOD, "store": "1 House St",
         "epay_salesperson": "Arora, Tanish", "storeops_name": "Arora, Tanish",
         "total_payout": 700.00},
        {"id": "r2", "org_id": OTHER, "period": PERIOD, "store": "2 Other Ave",
         "epay_salesperson": "Other, Rep", "storeops_name": "Other, Rep",
         "total_payout": 300.00}])
    # NO `account_config` ROW AT ALL for either tenant: nothing is declared, so the one home's house
    # vocabulary is the only thing that can answer, and a raw column read answers `[]`.
    db.seed("commcalc.account_config", [])
    return db


def _gp(db, org, period=PERIOD):
    from app.modules.commcalc import router as R
    return R._compute_gp(db, org, period)


def _resolved(db, org):
    from app.modules.account import coa
    return (coa._account_config(db, org) or {}).get("labour_vocabulary") or {}


class TestTheOneVocabularyReachesBothReports:
    @pytest.mark.parametrize("org", [HOUSE, OTHER])
    def test_a_tenant_that_declared_nothing_still_has_a_commission_vocabulary(self, books, org):
        """The premise. If this were empty the house default would be missing from the one home
        itself, and every assertion below would pass for the wrong reason."""
        assert _resolved(books, org).get("commission_names"), "the one home must answer"
        assert COMMISSION_ROW in _resolved(books, org)["commission_names"]

    @pytest.mark.parametrize("org", [HOUSE, OTHER])
    def test_the_gp_report_suppresses_the_typed_commission_row(self, books, org):
        """THE DEFECT, as a regression. With nothing declared the report read `[]` and the typed row
        booked on top of the ledger — $16,446.01 of it on the live September sheet."""
        supp = _gp(books, org)["labour_commission_suppressed"]
        assert supp["active"] is True, "the suppression must be ON, not 'not configured'"
        assert supp["total_suppressed"] > 0
        assert COMMISSION_ROW.lower() in [str(n).lower() for n in supp["names"]]

    @pytest.mark.parametrize("org,remaining", [(HOUSE, 3000.00), (OTHER, 0.00)])
    def test_the_typed_commission_is_out_of_the_expense_column(self, books, org, remaining):
        """It is not enough that a banner says so: the dollars must leave `exp_total`. What is left
        is the rent and nothing else — the other tenant typed no rent, so its column goes to zero."""
        rows = _gp(books, org)["store_rows"]
        assert rows, "the fixture trades in one store, so there must be a row"
        exp = round(sum(float(r.get("exp_total") or 0) for r in rows), 2)
        assert exp == remaining, exp
        # ...and the authoritative route is still deducted, so the labour is counted ONCE.
        assert round(sum(float(r.get("rep_pay") or 0) for r in rows), 2) > 0

    @pytest.mark.parametrize("org", [HOUSE, OTHER])
    def test_the_double_book_check_is_MEASURED_not_not_configured(self, books, org):
        """`not_configured` is the banner the live tenant got, and it is not a finding of zero: it
        says the question was never put. With the one home answering, it is always put."""
        verdict = _gp(books, org)["labour_double_booked"]["verdict"]
        assert verdict != "not_configured", "the vocabulary is never empty, so the check must run"

    @pytest.mark.parametrize("org", [HOUSE, OTHER])
    def test_the_report_and_the_statement_agree_on_what_the_vocabulary_IS(self, books, org):
        """One fact, one home. The report's own suppression names must be the resolved names the
        statement books by — not a copy, and not a raw column read."""
        gp_names = [str(n).lower() for n
                    in _gp(books, org)["labour_commission_suppressed"]["names"]]
        pl_names = [str(n).lower() for n in _resolved(books, org)["commission_names"]]
        assert sorted(gp_names) == sorted(pl_names)

    def test_one_tenants_declaration_never_decides_anothers(self, books):
        """The 2026-10-30 rule. A tenant that declares its OWN commission word is answered by it,
        and the other tenant is untouched."""
        books.seed("commcalc.account_config", [
            {"id": "c1", "org_id": OTHER,
             "labour_commission_expense_names": ["Spiff Payout"]}])
        assert [str(n).lower() for n in
                _gp(books, OTHER)["labour_commission_suppressed"]["names"]] == ["spiff payout"]
        assert COMMISSION_ROW.lower() in [
            str(n).lower() for n in _gp(books, HOUSE)["labour_commission_suppressed"]["names"]]


class TestTheWiringCannotComeUndone:
    def test_the_gp_path_does_not_read_the_raw_vocabulary_COLUMNS(self):
        """The lock in words. `labour_vocabulary.resolve` exists so that an empty column means the
        HOUSE names; a caller that selects the column instead gets `[]` and silently opts itself out
        of the rule. The existing lock forbids a second literal LIST, which is why this survived."""
        import re
        from app.modules.commcalc import router as R
        src = open(R.__file__).read()
        start = src.index("def _compute_gp(")
        body = src[start:src.index("\nasync def get_gp_report(", start)]
        code = "\n".join(ln.split("#")[0] for ln in body.split("\n"))
        for column in ("payroll_expense_names", "labour_commission_expense_names"):
            assert not re.search(r"select\(\s*['\"]%s['\"]" % column, code), column
