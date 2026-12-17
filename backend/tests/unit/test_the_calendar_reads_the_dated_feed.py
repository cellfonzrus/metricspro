"""Unit: §PAYABLES-03 — the cash calendar reads the feed that states the dates.

THE THREE FACTS UNDER TEST, each of which had no home before this change:

  1. **which column of a feed names its store** — asked as a DEFAULT (`business_address`) that is one
     org's feed column, so the processor-fed tenant's whole inbound half reported a setup fault and
     its calendar was blank (measured live 2026-12-17);
  2. **which column carries the feed's OWN settlement date** — the `statement_date` cadence read the
     EARNING column, so declaring "the feed stamps the pay day" placed money on the activation day;
  3. **which direction a line's money moves** — an inbound source summed its declared column whatever
     the sign, so a funding line read as NEGATIVE expected income on a report whose only purpose is
     to say what is arriving.

DB-FREE. Every assertion here is about a pure function; the wiring is asserted in
`tests/integration/test_cash_calendar_endpoint.py` over all four tenants.
"""
import pytest

from app.modules.commcalc import data_lineage_registry as lineage
from app.modules.payables import receipt_schedule as rs
from app.modules.payables import vendor_invoice as vi


# ── 1. WHICH COLUMN NAMES THE STORE ──────────────────────────────────────────────────────────────
def test_the_commission_sheet_names_a_processor_account_not_an_address():
    """The live defect, as one assertion. `raw_ma_commission` has no address column of any spelling;
    it names `merchant_account_id`, which is an ACCOUNT and reaches a store only through mig 314."""
    assert lineage.store_column("raw_ma_commission") == (
        "merchant_account_id", lineage.STORE_KEY_ACCOUNT)


def test_the_house_feed_still_names_its_store_by_address():
    """The tenant whose calendar worked must keep working, byte for byte."""
    assert lineage.store_column("raw_payment_detail") == (
        "business_address", lineage.STORE_KEY_STORE)


def test_a_feed_nobody_has_declared_answers_nothing_rather_than_guessing():
    assert lineage.store_column("raw_something_nobody_registered") is None
    assert lineage.declares_store_column("raw_something_nobody_registered") is False


def test_declared_to_name_no_store_is_not_the_same_answer_as_nobody_said():
    """Both read None through `store_column`, and a SCREEN must be able to tell them apart: one is a
    fact about the feed, the other is a gap in the registry."""
    assert lineage.store_column("raw_mi") is None
    assert lineage.declares_store_column("raw_mi") is True
    assert lineage.declares_store_column("raw_mi") != lineage.declares_store_column("raw_nope")


def test_no_declared_store_column_is_a_literal_this_module_invented():
    """Every declared column must really be on the feed it is declared for. The pairs below were
    read off the live database on 2026-12-17; the point of pinning them is that a future edit that
    invents a column (as the old default did, and as the old test fixture did) fails here."""
    for table, col in (("daily_sales_feed", "store"), ("raw_sales", "store"),
                       ("raw_payment_detail", "business_address"),
                       ("raw_comp_report", "business_address"),
                       ("raw_ma_commission", "merchant_account_id"),
                       ("raw_ma_daily_tx", "account_id"),
                       ("raw_ma_fulfillment", "business_address"),
                       ("raw_dlar_store", "store_code"), ("trade_in_return", "store_code")):
        assert lineage.store_column(table)[0] == col, table


# ── 2. THE FEED'S OWN SETTLEMENT DATE ────────────────────────────────────────────────────────────
def test_the_wallet_feed_states_its_own_settlement_date():
    assert lineage.settlement_date_column("raw_ma_daily_tx") == "due_date"
    assert lineage.states_its_own_settlement_date("raw_ma_daily_tx") is True


def test_the_earnings_sheet_states_no_payment_date_and_says_so():
    """The sheet records what was EARNED at activation. A reader that substituted its data-date
    column would be saying "earned" where the carrier said "paid"."""
    assert lineage.settlement_date_column("raw_ma_commission") is None
    assert lineage.states_its_own_settlement_date("raw_ma_commission") is False


def test_a_stamped_settlement_date_wins_and_is_never_recomputed():
    row = {"tx_date": "2026-12-01", "due_date": "2026-12-16"}
    got = rs.receipt_date_of_row(row, {"payout_cadence": "statement_date"},
                                 date_field="tx_date", settlement_field="due_date")
    assert got["date"] == "2026-12-16"
    assert got["basis"] == rs.BASIS_STATEMENT_FIELD
    assert got["measured"] is True


def test_the_statement_cadence_never_falls_back_to_the_earning_day():
    """THE DEFECT, as one assertion. With no settlement column the old code read `date_field` and
    reported a MEASURED receipt on the earning date. It must now refuse."""
    row = {"tx_date": "2026-12-01"}
    got = rs.receipt_date_of_row(row, {"payout_cadence": "statement_date"},
                                 date_field="tx_date", settlement_field=None)
    assert got["date"] is None
    assert got["measured"] is False
    assert got["basis"] == rs.BASIS_NO_SETTLEMENT_COLUMN
    assert rs.is_measured(rs.BASIS_NO_SETTLEMENT_COLUMN) is False


def test_a_feed_that_states_a_settlement_date_can_still_be_missing_one_on_a_row():
    """An unstamped row under a stamped cadence is UNMEASURED, not estimated by another rule."""
    got = rs.receipt_date_of_row({"tx_date": "2026-12-01", "due_date": None},
                                 {"payout_cadence": "statement_date"},
                                 date_field="tx_date", settlement_field="due_date")
    assert got["date"] is None and got["measured"] is False
    assert got["basis"] == rs.BASIS_NO_DATE


def test_the_derived_cadences_ignore_the_settlement_column_entirely():
    """A settlement column is the `statement_date` cadence's answer and nobody else's — a derived
    cadence that peeked at it would quietly become a second statement-date reading."""
    row = {"tx_date": "2026-12-01", "due_date": "2026-12-16"}
    got = rs.receipt_date_of_row(row, {"payout_cadence": "net_days_after_period_end",
                                       "payout_net_days": 30},
                                 date_field="tx_date", settlement_field="due_date")
    assert got["date"] == "2026-12-31"
    assert got["basis"] == rs.BASIS_NET_DAYS


def test_roll_up_dates_every_row_from_its_own_stamp():
    rows = [{"tx_date": "2026-12-01", "due_date": "2026-12-16", "amount": 100.0},
            {"tx_date": "2026-12-02", "due_date": "2026-12-17", "amount": 50.0},
            {"tx_date": "2026-12-03", "due_date": "2026-12-16", "amount": 25.0}]
    got = rs.roll_up(rows, {"payout_cadence": "statement_date"},
                     date_field="tx_date", settlement_field="due_date")
    by_day = {d["date"]: d for d in got["days"]}
    assert by_day["2026-12-16"]["amount"] == 125.0
    assert by_day["2026-12-17"]["amount"] == 50.0
    assert got["measured"] is True and got["unplaced_rows"] == 0


def test_roll_up_places_nothing_when_the_feed_has_no_settlement_column():
    rows = [{"tx_date": "2026-12-01", "amount": 100.0}]
    got = rs.roll_up(rows, {"payout_cadence": "statement_date"},
                     date_field="tx_date", settlement_field=None)
    assert got["days"] == []
    assert got["measured"] is False
    assert got["unplaced_rows"] == 1 and got["unplaced_amount"] == 100.0
    assert got["note"] == rs.NO_SETTLEMENT_COLUMN_NOTE


# ── 3. WHICH DIRECTION THE MONEY MOVES ───────────────────────────────────────────────────────────
def test_the_outbound_debt_test_is_unchanged_and_still_has_one_home():
    """The OUT side's reading of this column must not move: the two halves of one wallet feed
    reconcile only while each keeps answering the question it already answered."""
    assert vi.is_debt_line({"retail_cost": 199.99}) is True
    assert vi.is_debt_line({"retail_cost": -25.00}) is False
    assert vi.is_debt_line({"retail_cost": 0.0}) is False        # a 0.00 SIM assignment is no debt
    for bad in ({"retail_cost": None}, {"retail_cost": "n/a"}, {}):
        assert vi.is_debt_line(bad) is False


def test_the_inbound_direction_is_not_a_second_copy_of_the_debt_test():
    """A fixed `retail_cost < 0` beside `is_debt_line` was written and REMOVED: the inbound column
    and its sign are the tenant's declaration, so a hard-coded sign here would answer about one
    feed's spelling. The complement must not exist as a function."""
    assert not hasattr(vi, "is_credit_line")


@pytest.mark.parametrize("amount,convention,moves_in", [
    (100.0, "payout_positive", True),     # face value: a positive is money arriving
    (-100.0, "payout_positive", False),   # ...so a negative on that feed is money LEAVING
    (-100.0, "payout_negative", True),    # the statement convention: earnings written negative
    (100.0, "payout_negative", False),    # ...so a positive there is money leaving
    (0.0, "payout_positive", False),      # zero moves nothing in either direction
])
def test_money_in_is_judged_after_the_declared_sign_is_applied(amount, convention, moves_in):
    """THE `wallet_funding` DEFECT. November's funding column read as −$44,916.65 of *expected
    income* because the read summed whatever the declared column held. The direction test has to
    come AFTER the tenant's declared convention is applied, or it answers about the file's spelling
    instead of about the money."""
    from app.modules.payables import expected_receipts as er
    assert er.moves_money_in(amount, convention) is moves_in
