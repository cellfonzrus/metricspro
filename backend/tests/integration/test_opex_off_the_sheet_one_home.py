"""INTEGRATION: the chargeback expense has ONE home, and both reports read it.

Owner 2026-12-09: *"The gross profit report should read the same way the other reports read to be on
the same page"*, of the gap between the two reports' expense figures.

WHAT WAS LEFT after §ACCOUNT-03.9 put both reports on one labour vocabulary. Measured on production
(Cellfonz R Us): GP `exp_total` + `rep_pay` against the P&L's operating expenses came to **exactly
the P&L's `chargebacks` line** — September 3,161.02, October 2,040.32 — and nothing else. The books
carry distributor chargebacks as operating expense (`coa.build_inputs`, from
`distributor_chargebacks.expense_in_period` over `vip_invoice_lines`); **no expense sheet carries
them**, so the GP report's expense column could not see them and its reader compared two figures
that answer the same question differently.

AND IT IS NOT ONE PRODUCER. Measured live 2026-12-09, September: Cellfonz carries 3,161.02 of
DISTRIBUTOR chargebacks, LuxeLink nothing, and a third tenant 4,685.98 of chargebacks and -1,290.25
of misc charges from the COMMISSION LEDGER. *A report cannot reconcile to the books by naming the
producers it happens to know about*, so `coa.opex_off_the_sheet` is a REGISTRY of them —
`chargeback_expense_by_store` is one entry in it — and both `build_inputs` and the GP report
dereference it. The GP report then publishes `expenses_pl_basis`, the one figure that IS the P&L's
operating expenses, beside the columns it has always shown.

    python3 -m pytest tests/integration/test_opex_off_the_sheet_one_home.py -q
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
PERIOD = "October 2026"
#: the live config shape — FOUR COLUMNS on `commcalc.account_config`, which `coa._account_config`
#: folds into one dict. Seeded as columns here on purpose: a nested dict would read as "off" and
#: every assertion below would pass for the wrong reason.
DC_COLUMNS = {"distributor_chargeback_booking": "expense",
              "distributor_chargeback_locations": ["ACCOUNT"],
              "distributor_chargeback_one_off_names": ["Return Item Chargeback"],
              "distributor_chargeback_recurring_names": ["Monthly Chargeback"]}


@pytest.fixture
def books(fake_supabase):
    """One store per tenant, a typed rent row, and an invoice feed carrying one chargeback each.
    Only the house tenant has OPTED IN — the other has the same lines and books nothing, which is
    what proves the money follows the declaration and not the words on the feed."""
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
        {"id": "x2", "org_id": OTHER, "period": PERIOD, "store_code": "L-1",
         "expense_name": "Rent / Lease", "expense_type": "Fixed", "amount": 1000.00,
         "source_key": None}])
    db.seed("commcalc.rep_commissions", [
        {"id": "r1", "org_id": HOUSE, "period": PERIOD, "store": "1 House St",
         "epay_salesperson": "Arora, Tanish", "storeops_name": "Arora, Tanish",
         "total_payout": 700.00}])
    db.seed("commcalc.vip_invoice_lines", [
        {"id": "v1", "org_id": HOUSE, "period": PERIOD, "location": "ACCOUNT",
         "name": "Return Item Chargeback", "total": 2040.32},
        {"id": "v2", "org_id": HOUSE, "period": PERIOD, "location": "ACCOUNT",
         "name": "Monthly Chargeback", "total": 120.70},
        # the SAME words at the SAME location for a tenant that never opted in
        {"id": "v3", "org_id": OTHER, "period": PERIOD, "location": "ACCOUNT",
         "name": "Return Item Chargeback", "total": 9999.00}])
    db.seed("commcalc.account_config", [dict({"id": "c1", "org_id": HOUSE}, **DC_COLUMNS)])
    return db


def _gp(db, org, period=PERIOD):
    from app.modules.commcalc import router as R
    return R._compute_gp(db, org, period)


def _home(db, org, period=PERIOD):
    from app.modules.account import coa
    from app.modules.account import _period
    return coa.chargeback_expense_by_store(db, org, list(_period.period_keys(period)),
                                           coa._account_config(db, org))


class TestTheOneHomeAnswers:
    def test_the_configured_tenant_carries_both_legs(self, books):
        """One home, both legs, in the month each was billed — 2,040.32 + 120.70."""
        assert round(sum(_home(books, HOUSE).values()), 2) == 2161.02

    def test_a_tenant_THAT_NEVER_OPTED_IN_CARRIES_NOTHING(self, books):
        """RULE TWO with an empty house default: the same words on the same feed book nothing for a
        tenant that declared nothing. Not a zero that happens to be right — a declaration not made."""
        assert _home(books, OTHER) == {}

    def test_the_answer_is_keyed_the_way_the_pl_books_it(self, books):
        """The P&L adds this at a store key, so the home must answer in the same spelling rather
        than leaving each caller to normalise a location of its own."""
        assert list(_home(books, HOUSE)) == ["account"] or list(_home(books, HOUSE)) == ["ACCOUNT"]

    def test_an_unreadable_feed_books_nothing_and_does_not_raise(self, books, monkeypatch):
        """The P&L's inline version swallowed every failure, and this must too: a report that cannot
        read the invoice feed is a report with no chargeback line, never a 500."""
        from app.modules.account import coa
        monkeypatch.setattr(coa, "_fetch_all",
                            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no relation")))
        assert _home(books, HOUSE) == {}


class TestBothReportsReadIt:
    def test_the_pl_still_books_exactly_what_it_booked_before(self, books):
        """The refactor moves no dollar: `build_inputs` must still carry the same chargeback money
        at the same keys, now by dereferencing the home instead of doing it inline."""
        from app.modules.account import coa
        leg = (coa.build_inputs(books, HOUSE, PERIOD) or {}).get("chargebacks") or {}
        booked = round(sum(float(v or 0) for v in (leg.get("by_store") or {}).values())
                       + float(leg.get("company_wide") or 0), 2)
        assert booked == 2161.02, leg

    def test_the_gp_report_publishes_the_PL_BASIS_expense_total(self, books):
        """THE OWNER'S ASK, as one number: expenses on the P&L's own basis = the expense sheet, plus
        rep pay (its own column here, operating expense there), plus the chargebacks no sheet holds.
        3,000.00 + 700.00 + 2,161.02."""
        tot = _gp(books, HOUSE)["totals"]
        assert round(float(tot["expenses_pl_basis"]), 2) == 5861.02

    def test_that_total_is_the_sum_of_the_three_parts_it_names(self, books):
        """A bridge a reader cannot take apart is a number they have to trust. Each term is
        published beside it, and they add up to it."""
        tot = _gp(books, HOUSE)["totals"]
        parts = round(float(tot["exp_total"]) + float(tot["rep_pay"])
                      + float(tot["opex_off_the_sheet"]), 2)
        assert parts == round(float(tot["expenses_pl_basis"]), 2)

    def test_the_long_standing_columns_are_UNMOVED(self, books):
        """Nothing restates what the report has always shown: `exp_total` is still the expense sheet
        and `rep_pay` is still its own column. The new figure sits beside them."""
        tot = _gp(books, HOUSE)["totals"]
        assert round(float(tot["exp_total"]), 2) == 3000.00
        assert round(float(tot["rep_pay"]), 2) == 700.00

    def test_net_profit_is_UNMOVED_too(self, books):
        """The two reports answer different questions and the GP report's own answer is not being
        changed under its reader — only a figure they can compare is being added."""
        gp = _gp(books, HOUSE)
        assert round(float(gp["totals"]["net_profit"]), 2) == round(
            float(gp["totals"]["total_rev"]) - 700.00 - 3000.00
            - float(gp["totals"]["net_phone_cost"]), 2)

    def test_an_unconfigured_tenant_gets_a_PL_BASIS_EQUAL_to_its_own_columns(self, books):
        """No chargebacks declared means no bridging term, not a missing figure."""
        tot = _gp(books, OTHER)["totals"]
        assert round(float(tot["opex_off_the_sheet"]), 2) == 0.00
        assert round(float(tot["expenses_pl_basis"]), 2) == round(
            float(tot["exp_total"]) + float(tot["rep_pay"]), 2)

    def test_one_tenants_chargeback_never_reaches_the_other(self, books):
        """The security half of the multi-tenant rule, on a feed where both tenants carry the same
        words at the same location."""
        assert round(float(_gp(books, OTHER)["totals"]["opex_off_the_sheet"]), 2) == 0.00
        assert round(float(_gp(books, HOUSE)["totals"]["opex_off_the_sheet"]), 2) == 2161.02

    def test_the_report_SAYS_what_the_pl_basis_total_is_made_of(self, books):
        """Derived words, so the sentence cannot describe a bridge the figures do not have."""
        note = str(_gp(books, HOUSE)["totals"].get("expenses_pl_basis_note") or "")
        assert "rep" in note.lower() and "chargeback" in note.lower()


class TestTheWiringCannotComeUndone:
    def test_neither_caller_reads_the_invoice_feed_for_itself(self):
        """One home means one reader. A second `vip_invoice_lines` + chargeback-config read is the
        duplicate the index rules forbid, and it would drift the moment the config shape changed."""
        import inspect
        from app.modules.commcalc import router as R
        src = inspect.getsource(R._compute_gp)
        assert "vip_invoice_lines" not in src
        assert "opex_off_the_sheet(" in src

    def test_the_pl_dereferences_the_home_instead_of_deriving_it_inline(self):
        import inspect
        from app.modules.account import coa
        src = inspect.getsource(coa.build_inputs)
        assert "chargeback_expense_by_store" in src
        assert "expense_in_period" not in src, "the inline derivation must be gone"


class TestTheRegistryIsNotOneProducer:
    """The second producer, with the ledger's own reads stood in for: seeding a whole commission
    ledger would test `ledger_pnl`, which has its own 200-check harness. What must be proved HERE is
    that the registry adds both producers, filters to OPEX, and asks the source question."""

    def _ledger(self, monkeypatch, by_line, source="ledger"):
        from app.modules.account import coa, ledger_pnl
        from app.modules.commcalc import commission_ledger
        monkeypatch.setattr(ledger_pnl, "load_ledger_rows", lambda *a, **k: [{"x": 1}])
        monkeypatch.setattr(ledger_pnl, "resolve_source",
                            lambda *a, **k: ledger_pnl.SOURCE_LEDGER if source == "ledger"
                            else ledger_pnl.SOURCE_FEEDS)
        monkeypatch.setattr(ledger_pnl, "ledger_bookings",
                            lambda *a, **k: {"by_line": dict(by_line)})
        monkeypatch.setattr(commission_ledger, "load_buckets_meta", lambda *a, **k: ([], {}))
        return coa

    def test_both_producers_are_added(self, books, monkeypatch):
        """The live third-org shape: a ledger chargebacks line AND a ledger misc charge inside
        store_opex, beside the distributor chargebacks this tenant also carries."""
        coa = self._ledger(monkeypatch, {"chargebacks": 4685.98, "store_opex": -1290.25})
        off = coa.opex_off_the_sheet(books, HOUSE, PERIOD)
        assert round(off["chargebacks"], 2) == round(2161.02 + 4685.98, 2)
        assert round(off["store_opex"], 2) == -1290.25

    def test_a_line_that_is_not_OPEX_is_left_out(self, books, monkeypatch):
        """The bridge is to OPERATING EXPENSES. A revenue or COGS line the ledger books belongs to
        another comparison, and adding it here would make the figure wrong in a way that still
        looks like arithmetic."""
        coa = self._ledger(monkeypatch, {"comm_recv": 50000.00, "chargebacks": 10.00})
        off = coa.opex_off_the_sheet(books, HOUSE, PERIOD)
        assert "comm_recv" not in off
        assert round(off["chargebacks"], 2) == round(2161.02 + 10.00, 2)

    def test_under_the_FEEDS_source_the_ledger_books_nothing_here_either(self, books, monkeypatch):
        """The house default. Those dollars never reach the P&L, so counting them in the bridge
        would overstate it for every tenant that has not switched — the exact shape of the defect
        this whole change exists to remove."""
        coa = self._ledger(monkeypatch, {"chargebacks": 4685.98}, source="feeds")
        assert round(coa.opex_off_the_sheet(books, HOUSE, PERIOD)["chargebacks"], 2) == 2161.02

    def test_an_unreadable_ledger_leaves_the_other_producer_standing(self, books, monkeypatch):
        """Never raises, and never discards what it COULD read."""
        from app.modules.account import coa, ledger_pnl
        monkeypatch.setattr(ledger_pnl, "load_ledger_rows",
                            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no relation")))
        assert round(coa.opex_off_the_sheet(books, HOUSE, PERIOD)["chargebacks"], 2) == 2161.02
