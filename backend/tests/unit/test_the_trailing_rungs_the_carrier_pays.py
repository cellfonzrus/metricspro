"""THE TRAILING RUNGS THE CARRIER ACTUALLY PAYS reach the Commission Received report
(index §COMMCALC-139).

OWNER, 2026-12-20, reading that report: *"as per teh report are we saying that we are not receiving
the m2-m6 for any of the stores and the rest of the commssioin we are receiving is for only m1"*.

Measured live, the three months to November 2026 on the MA/VidaPay-fed tenant: the report showed
**$6,486.26** of M2-M12 — the commission SHEET's `spiff_m2..m6` columns, read correctly, which that
carrier leaves blank — against **$263,331.61** the carrier paid as cash rows on the daily-transaction
feed and the P&L had already booked. THE REGRESSION FOR THAT GAP is `test_the_measured_gap_closes`.

DB-FREE. Every rule under test is pure: the rung is `commission_ledger.month_leg_of`'s, the
vocabulary is the ORG's `declared_spiff_order_types`, and which feed states a rung is
`books_month_spiff_from`'s (mig 1087). Nothing here re-derives any of the three.
"""
import pytest

from app.modules.account import ma_store_pnl as MSP
from app.modules.commcalc import commission_legs as LEGS
from app.modules.commcalc import commission_received as CR
from app.modules.commcalc import ma_store_money as MSM

pytestmark = pytest.mark.unit

COL = MSM.account_column("raw_ma_daily_tx")
PERIOD_KEY = {"November 2026": "November 2026", "2026-11": "November 2026"}
PERIODS = ["November 2026"]
INDEX = {"170075": "2414 W Cermak Rd", "170405": "4640-A W Diversey Ave"}

#: The MA-fed tenant's OWN declaration, as production holds it (measured 2026-12-20).
LUX_CFG = dict(MSP.default_config(),
               store_attribution=True,
               month_spiff_source=MSP.BASIS_RECEIVED,
               month_spiff_source_by_rung={"m1": MSP.BASIS_EARNED},
               spiff_order_types=["PostPaid Additional Spiff", "Retroactive Postpaid Spiff"])

#: A SECOND tenant's vocabulary, deliberately nothing like the first's — the cross-tenant control.
OTHER_CFG = dict(MSP.default_config(),
                 store_attribution=True,
                 month_spiff_source=MSP.BASIS_RECEIVED,
                 spiff_order_types=["Loyalty Bonus Payout"])


def _row(account, order_type, product, retail):
    """One daily-transaction row. `retail_cost` is NEGATIVE on this feed when money comes IN."""
    return {"period": "November 2026", COL: account, "order_type": order_type,
            "product_name": product, "retail_cost": retail, "merchant_discount": 0.0}


ROWS = [
    _row("170075", "PostPaid Additional Spiff", "TBV MONTH 2 New Activation Commission", -100.0),
    _row("170075", "PostPaid Additional Spiff", "TBV MONTH 3 New Activation SPF", -50.0),
    _row("170405", "PostPaid Additional Spiff", "TBV MONTH 6 New Activation SPF", -25.0),
    _row("170405", "Retroactive Postpaid Spiff", "TBV MONTH 2 New Activation SPF", -10.0),
    # The FIRST month on the cash feed — this tenant states rung 1 on the commission SHEET, so this
    # row must book NOTHING here. It is the retroactive first-month cash, the same money at a lag.
    _row("170075", "PostPaid Additional Spiff", "Total Wireless 5G $55 New Activation Commission",
         -999.0),
    # A spiff row whose label names no month at all: its own unlabelled rung, never guessed into M1.
    _row("170075", "PostPaid Additional Spiff", "Premium Store Spiff", -40.0),
    # NOT a spiff family at all — the airtime residual. It must not be swept in.
    _row("170075", "Postpaid Residual Order", "Total Wireless Residual", -1000.0),
]


def _group(cfg=LUX_CFG, rows=None):
    return MSM.group_spiffs(rows if rows is not None else ROWS, PERIOD_KEY,
                            MSM.store_of_index(INDEX), None, cfg)


def _by_rung(rows):
    out = {}
    for r in rows:
        k = LEGS.ladder_key(r["rung"])
        out[k] = round(out.get(k, 0.0) + r["amount"], 2)
    return out


# ── A. THE RUNG, THE VOCABULARY AND THE FEED ────────────────────────────────────────────────────
def test_the_trailing_rungs_are_read_out_of_the_cash_feed():
    assert _by_rung(_group()) == {"2": 110.0, "3": 50.0, "6": 25.0,
                                  LEGS.LADDER_UNKNOWN: 40.0}


def test_a_rung_this_org_states_on_the_sheet_books_nothing_here():
    """mig 1087's no-double-count invariant, from the cash side. The $999 first-month row is real
    money — it is simply reported by the OTHER feed, and reporting it here too would count one rung
    twice out of two feeds that carry the same money at a lag (§COMMCALC-17.5)."""
    assert "1" not in _by_rung(_group())


def test_without_a_per_rung_map_every_rung_comes_off_the_cash_feed():
    cfg = dict(LUX_CFG, month_spiff_source_by_rung={})
    assert _by_rung(_group(cfg))["1"] == 999.0


def test_an_unlabelled_spiff_row_is_its_own_rung_and_is_never_guessed_into_the_first_month():
    rungs = _by_rung(_group())
    assert rungs[LEGS.LADDER_UNKNOWN] == 40.0
    assert LEGS.ladder_label(LEGS.LADDER_UNKNOWN) == LEGS.LADDER_UNKNOWN_LABEL


def test_the_residual_order_is_not_trailing_commission():
    assert all(abs(r["amount"]) != 1000.0 for r in _group())


def test_the_store_grain_is_the_orgs_own_account_index():
    stores = {(r["store"], LEGS.ladder_key(r["rung"])): r["amount"] for r in _group()}
    assert stores[("2414 W Cermak Rd", "2")] == 100.0
    assert stores[("4640-A W Diversey Ave", "2")] == 10.0
    assert stores[("4640-A W Diversey Ave", "6")] == 25.0


def test_an_account_the_index_cannot_name_keeps_the_honest_miss_key():
    rows = [_row("999999", "PostPaid Additional Spiff", "TBV MONTH 4 SPF", -5.0)]
    assert [(r["store"], r["rung"]) for r in _group(rows=rows)] == [(MSM.MISS_KEY, 4)]


def test_the_row_count_survives_the_cell_fold():
    """Two rows on one (account, order_type, product) cell fold to one classifier call and must
    still report TWO lines — the fold is a cost saving, not a loss of fact."""
    rows = [_row("170075", "PostPaid Additional Spiff", "TBV MONTH 2 SPF", -7.0)] * 2
    got = _group(rows=rows)
    assert [(r["rung"], r["amount"], r["n"]) for r in got] == [(2, 14.0, 2)]


# ── B. ONE TENANT'S VOCABULARY NEVER REACHES ANOTHER'S READ (directive 2026-10-30) ──────────────
def test_a_tenant_that_declares_other_words_identifies_nothing_in_these_rows():
    assert _group(OTHER_CFG) == []


def test_that_tenants_own_words_do_identify_its_own_rows():
    rows = [_row("170075", "Loyalty Bonus Payout", "TBV MONTH 5 Bonus", -60.0)]
    assert _by_rung(_group(OTHER_CFG, rows)) == {"5": 60.0}
    assert _group(LUX_CFG, rows) == [], "and the first tenant must not read the second's family"


def test_the_family_match_is_case_insensitive_like_the_classifier():
    rows = [_row("170075", "postpaid ADDITIONAL spiff", "TBV MONTH 2 SPF", -3.0)]
    assert _by_rung(_group(LUX_CFG, rows)) == {"2": 3.0}


def test_nothing_declared_means_nothing_identified_and_the_surface_says_so():
    cfg = dict(LUX_CFG, spiff_order_types=[])
    assert MSP.declared_spiff_order_types(cfg) == frozenset()
    assert _group(cfg) == []
    note = MSP.spiff_vocabulary_note(cfg)
    assert note and "declared no order-type family" in note


def test_there_is_nothing_to_say_when_the_org_states_no_rung_on_this_feed():
    assert MSP.spiff_vocabulary_note(dict(MSP.default_config(), spiff_order_types=[])) is None


def test_the_house_default_is_no_carrier_s_words():
    """The one place a house default is BANNED is a vocabulary a tenant declares. A caller that has
    not asked the org must not be able to answer."""
    assert MSP.declared_spiff_order_types(MSP.default_config()) == frozenset()


def test_a_declared_family_is_allow_listed_before_it_reaches_a_filter_expression():
    """A declaration is TENANT-SUPPLIED TEXT and the narrowing is a PostgREST filter grammar, so the
    control is an allow-list, not an escaping rule: a family holding anything else is still honoured
    — by reading the whole feed and letting the classifier decide — so refusing to narrow costs
    correctness nothing and leaves no escaping rule to get wrong."""
    assert set("PostPaid Additional Spiff") <= MSM.SAFE_FILTER_CHARS
    for hostile in ('x","y', "a&select=*", "a(b)", "a,b", "a\nb", "a*b", "a\\b"):
        assert not set(hostile) <= MSM.SAFE_FILTER_CHARS, hostile


# ── C. THE REPORT — THE MEASURED GAP, AND THE RUNG REPORTED ONCE ────────────────────────────────
#: The sheet row behind the $6,486.26 the report used to show. `spiff_m2`/`spiff_m4` carry a few
#: hundred dollars a month and `spiff_m3`/`m5`/`m6` are literally 0.00 every month (measured).
SHEET_ROW = {"period": "November 2026", "store": "2414 W Cermak Rd",
             "spiff_m1": -24921.19, "spiff_m2": -965.00, "spiff_m3": 0.0,
             "spiff_m4": -1086.76, "spiff_m5": 0.0, "spiff_m6": 0.0, "n": 1231}
COMPONENTS = ["device_margin", "consumer_margin", "consumer_financing", "rebate", "wallet_funding",
              "fees_margin", "spiff_m1", "spiff_m2", "spiff_m3", "spiff_m4", "spiff_m5", "spiff_m6"]
#: The November cash figure the P&L had already booked, measured live.
CASH_ROWS = [{"period": "November 2026", "store": "2414 W Cermak Rd", "rung": n, "amount": a,
              "n": 1}
             for n, a in ((2, 20609.52), (3, 19534.37), (4, 18022.77), (5, 12944.57),
                          (6, 11369.50), (None, 1200.00))]


def _breakout(**kw):
    return CR.build_breakout(PERIODS, LEGS.default_classifier(), components=COMPONENTS,
                             period_key=PERIOD_KEY, **kw)


def _group_total(out, group, key):
    return next((g[key] for g in out["groups"] if g["group"] == group), 0.0)


def test_the_measured_gap_closes():
    """THE REGRESSION. Before: the sheet alone, $2,051.76 of M2-M12 for November. After: the rungs
    the carrier paid, $82,480.73 — which is the figure the P&L books (index §COMMCALC-139)."""
    before = _breakout(ma_rows=[SHEET_ROW])
    assert _group_total(before, CR.G_COMMISSION, "m2_12") == 2051.76

    after = _breakout(ma_rows=[SHEET_ROW], ma_spiff_rows=CASH_ROWS,
                      sheet_states_rung=MSM.sheet_states_rung(LUX_CFG))
    assert _group_total(after, CR.G_COMMISSION, "m2_12") == 82480.73


def test_the_first_month_does_not_move_and_comes_from_the_feed_that_states_it():
    after = _breakout(ma_rows=[SHEET_ROW], ma_spiff_rows=CASH_ROWS,
                      sheet_states_rung=MSM.sheet_states_rung(LUX_CFG))
    assert _group_total(after, CR.G_COMMISSION, "m1") == 24921.19
    sheet = next(s for s in after["streams"] if s["key"] == "comm_ma")
    assert sheet["legs"].get("1") == 24921.19


def test_a_rung_is_never_reported_out_of_both_feeds():
    """The sheet's own M2 and M4 ($2,051.76) are SUPPRESSED, because this org states those rungs on
    the cash feed. Adding both would count one rung twice."""
    after = _breakout(ma_rows=[SHEET_ROW], ma_spiff_rows=CASH_ROWS,
                      sheet_states_rung=MSM.sheet_states_rung(LUX_CFG))
    sheet = next(s for s in after["streams"] if s["key"] == "comm_ma")
    assert sheet["m2_12"] == 0.0
    assert sorted(sheet["meta"]["rungs_stated_on_the_cash_feed"]) == [
        "spiff_m2", "spiff_m3", "spiff_m4", "spiff_m5", "spiff_m6"]


def test_the_sheet_keeps_every_rung_when_the_org_states_them_there():
    cfg = dict(LUX_CFG, month_spiff_source=MSP.BASIS_EARNED, month_spiff_source_by_rung={})
    out = _breakout(ma_rows=[SHEET_ROW], sheet_states_rung=MSM.sheet_states_rung(cfg))
    assert _group_total(out, CR.G_COMMISSION, "m2_12") == 2051.76


def test_a_caller_that_asks_nothing_is_byte_identical_to_before():
    """Every org that is not on the cash feed — three of the four live tenants — must not move."""
    assert _breakout(ma_rows=[SHEET_ROW]) == _breakout(ma_rows=[SHEET_ROW],
                                                       sheet_states_rung=None)


def test_a_margin_column_is_never_dropped_as_if_it_were_a_rung():
    kept, dropped = CR.ma_sheet_components(COMPONENTS, LEGS.default_classifier(),
                                           MSM.sheet_states_rung(LUX_CFG))
    assert "rebate" in kept and "device_margin" in kept and "fees_margin" in kept
    assert set(dropped) == {"spiff_m2", "spiff_m3", "spiff_m4", "spiff_m5", "spiff_m6"}


def test_the_ladder_resums_to_the_stream_total():
    out = _breakout(ma_rows=[SHEET_ROW], ma_spiff_rows=CASH_ROWS,
                    sheet_states_rung=MSM.sheet_states_rung(LUX_CFG))
    assert out["identity_ok"], out["identity"]
    cash = next(s for s in out["streams"] if s["key"] == "comm_ma_tx")
    assert round(sum(cash["legs"].values()), 2) == cash["total"] == 83680.73
    assert cash["in_total"] and cash["group"] == CR.G_COMMISSION


def test_the_unlabelled_cash_rung_is_unsplit_and_not_the_first_month():
    out = _breakout(ma_spiff_rows=CASH_ROWS, sheet_states_rung=MSM.sheet_states_rung(LUX_CFG))
    cash = next(s for s in out["streams"] if s["key"] == "comm_ma_tx")
    assert cash["unsplit"] == 1200.0 and cash["m1"] == 0.0


def test_the_store_axis_carries_the_cash_rungs():
    out = CR.build_breakout(PERIODS, LEGS.default_classifier(), components=COMPONENTS,
                            period_key=PERIOD_KEY, ma_spiff_rows=CASH_ROWS, by_store=True,
                            sheet_states_rung=MSM.sheet_states_rung(LUX_CFG))
    cell = out["by_store_series"][CR.G_COMMISSION][0]["by_store"]["2414 W Cermak Rd"]
    assert cell["total"] == 83680.73
    assert cell["ladder"]["2"] == 20609.52
