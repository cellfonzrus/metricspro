"""Unit: the closing drawer is every tender the TENANT declared as cash (§29.15, owner 2026-12-02).

Owner, verbatim: *"the total cash should be the total for pos a and pos b"* … *"it should still show
the pos a and pos b separately for accounting and dm verification purposes"*.

THE DEFECT, as a general fact rather than as POS B: "which of a row's declared amounts is cash" was
answered from a FIXED list of seven columns instead of from the tender axis the tenant declared.
`commcalc.closing_tender_def.recon_class` has carried the answer since mig 111 and nobody read it.

These are the LOGIC tests. The wiring (which org's declaration answers a request, and that one
tenant's vocabulary cannot reach another's read) is
tests/integration/test_closing_total_cash_endpoint.py; the design lock is
backend/harness_declared_tender_legs.py.
"""
import pytest

from app.modules.closing import envelope_report as ER
from app.modules.closing import tender_config as TC
from app.modules.closing import verified_overlay as VO

HOUSE_KEYS = ["cash", "credit", "ext_cc", "gift", "store_acct", "zelle", "acima"]
HOUSE_LABELS = {k: k.replace("_", " ").title() for k in HOUSE_KEYS}

# The two live declarations, as commcalc.closing_tender_def holds them (read 2026-12-02).
NY_DEFS = [
    {"tender_key": "cash", "label": "Cash POS A", "recon_class": "cash", "include_in_total": True},
    {"tender_key": "cash_pos_b", "label": "Cash POS B", "recon_class": "cash", "include_in_total": True},
    {"tender_key": "credit", "label": "Credit POS A", "recon_class": "card", "include_in_total": True},
    {"tender_key": "credit_pos_b", "label": "Credit POS B", "recon_class": "card", "include_in_total": True},
    {"tender_key": "ext_cc", "label": "External Credit Card", "recon_class": "card", "include_in_total": False},
]
LUX_DEFS = [
    {"tender_key": "cash", "label": "Cash", "recon_class": "cash", "include_in_total": True},
    {"tender_key": "credit", "label": "Credit", "recon_class": "card", "include_in_total": True},
    {"tender_key": "ext_cc", "label": "External Credit Card", "recon_class": "card", "include_in_total": True},
    {"tender_key": "external_payment", "label": "External Payment", "recon_class": "other", "include_in_total": True},
]

NY_AXIS = TC.declared_axis(NY_DEFS, HOUSE_KEYS, HOUSE_LABELS)
LUX_AXIS = TC.declared_axis(LUX_DEFS, HOUSE_KEYS, HOUSE_LABELS)
HOUSE_AXIS = TC.declared_axis([], HOUSE_KEYS, HOUSE_LABELS)


def modern(**kw):
    r = {"t_cash": 0.0, "t_credit": 0.0, "t_ext_cc": 0.0, "t_gift": 0.0, "t_store_acct": 0.0,
         "t_zelle": 0.0, "t_acima": 0.0, "epay_on_cash": 0.0, "store_cash": 0.0, "store_cc": 0.0,
         "epay_cash": 0.0, "epay_cc": 0.0, "other_account": 0.0}
    r.update(kw)
    return r


# The row the owner pasted: Manan Ali, store 7710, 2026-12-01.
MANAN = modern(t_cash=53.0, t_credit=543.23, store_cash=53.0, store_cc=543.23,
               tenders={"cash_pos_b": 96.0, "credit_pos_b": 427.45})


class TestTheReportedRow:
    """The regression the owner reported, to the cent."""

    def test_the_drawer_adds_both_registers(self):
        assert ER.declared_total_cash(MANAN, NY_AXIS) == 149.0      # was 53.00

    def test_the_card_leg_adds_both_registers_too(self):
        # The sibling: wrong in the same rows for the same reason. $3,055.28 live across 14 rows.
        assert ER.declared_total_card(MANAN, NY_AXIS) == 970.68     # was 543.23

    def test_each_register_stays_visible_under_the_tenants_own_label(self):
        # "it should still show the pos a and pos b separately for accounting and dm verification"
        parts = ER.declared_legs(MANAN, NY_AXIS)["parts"]["cash"]
        assert [(p["label"], p["amount"]) for p in parts] == [("Cash POS A", 53.0), ("Cash POS B", 96.0)]

    def test_the_breakdown_line_is_the_servers_and_is_worded_from_the_declaration(self):
        parts = ER.declared_legs(MANAN, NY_AXIS)["parts"]["cash"]
        assert TC.legs_label(parts) == "Cash POS A $53.00 · Cash POS B $96.00"

    def test_a_single_register_leg_gets_no_breakdown_line(self):
        assert TC.legs_label([{"key": "cash", "label": "Cash", "amount": 53.0}]) == ""

    @pytest.mark.parametrize("pos_b_cash", [96.0, 20.0, 16.0, 27.0])   # live amounts, 2026-12-02
    def test_every_live_second_register_amount_reaches_the_drawer(self, pos_b_cash):
        row = modern(t_cash=10.0, tenders={"cash_pos_b": pos_b_cash})
        assert ER.declared_total_cash(row, NY_AXIS) == round(10.0 + pos_b_cash, 2)


class TestTheAxisIsRequired:
    """A caller that has not asked the org must not be able to answer (owner directive 2026-10-30)."""

    def test_declared_legs_refuses_a_missing_axis(self):
        with pytest.raises(TypeError):
            ER.declared_legs(MANAN, None)

    def test_the_drawer_refuses_a_missing_axis(self):
        with pytest.raises(TypeError):
            ER.declared_total_cash(MANAN, None)

    def test_the_drawer_cannot_be_called_without_an_axis_at_all(self):
        with pytest.raises(TypeError):
            ER.declared_total_cash(MANAN)                    # no default: that is the point

    def test_nothing_declared_does_not_borrow_another_tenants_vocabulary(self):
        assert ER.declared_total_cash(MANAN, HOUSE_AXIS) == 53.0

    def test_and_the_undeclared_money_is_named_rather_than_dropped(self):
        legs = ER.declared_legs(MANAN, HOUSE_AXIS)
        assert [p["key"] for p in legs["unclassified"]] == ["cash_pos_b", "credit_pos_b"]

    def test_an_undeclared_amount_is_in_no_leg(self):
        legs = ER.declared_legs(MANAN, HOUSE_AXIS)
        assert (legs["cash"], legs["card"], legs["other"]) == (53.0, 543.23, 0.0)

    def test_a_zero_on_an_undeclared_key_reports_nothing(self):
        row = modern(t_cash=5.0, tenders={"cash_pos_b": 0.0})
        assert ER.declared_legs(row, HOUSE_AXIS)["unclassified"] == []


class TestEveryTenant:
    """Each tenant answered against its OWN declaration (multi-tenant rule, 2026-10-30)."""

    LUX = modern(t_cash=400.0, t_credit=900.0, t_ext_cc=120.0, store_cash=400.0, store_cc=1020.0,
                 tenders={"external_payment": 250.0})

    def test_a_tenant_that_declares_its_extra_tender_as_other_keeps_its_cash_unmoved(self):
        assert ER.declared_total_cash(self.LUX, LUX_AXIS) == 400.0

    def test_and_keeps_the_external_credit_it_does_count_in_its_card_leg(self):
        assert ER.declared_total_card(self.LUX, LUX_AXIS) == 1020.0

    def test_and_that_money_is_other_not_undeclared(self):
        legs = ER.declared_legs(self.LUX, LUX_AXIS)
        assert (legs["other"], legs["unclassified"]) == (250.0, [])

    def test_one_tenants_declaration_cannot_reach_another_tenants_read(self):
        legs = ER.declared_legs(MANAN, LUX_AXIS)
        assert legs["cash"] == 53.0
        assert [p["key"] for p in legs["unclassified"]] == ["cash_pos_b", "credit_pos_b"]

    def test_and_the_reverse_direction_too(self):
        legs = ER.declared_legs(self.LUX, NY_AXIS)
        assert [p["key"] for p in legs["unclassified"]] == ["external_payment"]

    def test_a_tender_declared_out_of_the_total_is_excluded_not_lost(self):
        legs = ER.declared_legs(modern(t_cash=5.0, t_ext_cc=70.0), NY_AXIS)
        assert legs["card"] == 0.0
        assert [p["key"] for p in legs["excluded"]] == ["ext_cc"]


class TestBothColumnEras:
    LEGACY = {"store_cash": 10.0, "epay_cash": 744.0, "store_cc": 60.0, "epay_cc": 5.0,
              "other_account": 12.0}

    def test_a_pre_mig_103_rows_drawer_is_unchanged(self):
        assert ER.declared_total_cash(self.LEGACY, HOUSE_AXIS) == 754.0

    def test_a_pre_mig_103_rows_card_and_other_legs_are_unchanged(self):
        legs = ER.declared_legs(self.LEGACY, HOUSE_AXIS)
        assert (legs["card"], legs["other"]) == (65.0, 12.0)

    def test_a_pre_mig_103_row_with_a_declared_second_register_still_gets_it(self):
        row = {**self.LEGACY, "tenders": {"cash_pos_b": 6.0}}
        assert ER.declared_total_cash(row, NY_AXIS) == 760.0

    @pytest.mark.parametrize("row", [modern(t_cash=273.0), modern(store_cash=450.0, t_cash=0),
                                     modern(t_cash=0.0), {},
                                     {"store_cash": 10.0, "epay_cash": 744.0}])
    def test_a_tenant_with_no_second_register_is_byte_identical(self, row):
        assert ER.declared_total_cash(row, HOUSE_AXIS) == ER.standard_cash_column(row)

    def test_the_custom_tender_column_is_a_declared_input_column(self):
        # A column not asked for reads as $0.00 and is indistinguishable from a register that took
        # no cash — which is how the second register came to be off the narrow-select screens.
        assert TC.CUSTOM_TENDER_COLUMN in ER.CLOSING_COLUMNS

    def test_a_jsonb_key_shadowing_a_physical_column_cannot_double_count(self):
        row = modern(t_cash=50.0, tenders={"cash": 999.0})
        assert ER.declared_total_cash(row, NY_AXIS) == 50.0

    @pytest.mark.parametrize("junk", [None, "", "x", [], {}])
    def test_junk_in_the_jsonb_is_money_safe(self, junk):
        row = modern(t_cash=50.0, tenders={"cash_pos_b": junk})
        assert ER.declared_total_cash(row, NY_AXIS) == 50.0


class TestADmCorrection:
    """A corrected store-day is the DM's figure, never the DM's figure plus the second register."""

    def _agg(self):
        return {"store_cash": 53.0, "t_cash": 53.0, "epay_cash": 0.0, "t_cash_custom": 96.0,
                "store_cc": 543.23, "t_credit": 543.23, "t_ext_cc": 0.0, "epay_cc": 0.0,
                "t_card_custom": 427.45}

    def test_a_cash_correction_zeroes_the_custom_cash_sibling(self):
        agg = self._agg()
        VO.apply_overlay(agg, {"dm_store_cash": 200.0})
        assert (agg["t_cash"], agg["t_cash_custom"]) == (200.0, 0.0)
        assert round(agg["epay_cash"] + agg["store_cash"] + agg["t_cash_custom"], 2) == 200.0

    def test_a_card_correction_zeroes_the_custom_card_sibling(self):
        agg = self._agg()
        VO.apply_overlay(agg, {"dm_store_cc": 1000.0})
        assert (agg["store_cc"], agg["t_card_custom"]) == (1000.0, 0.0)

    def test_a_card_correction_leaves_the_cash_legs_alone(self):
        agg = self._agg()
        VO.apply_overlay(agg, {"dm_store_cc": 1000.0})
        assert (agg["t_cash"], agg["t_cash_custom"]) == (53.0, 96.0)

    def test_an_external_credit_split_correction_still_zeroes_the_custom_card_leg(self):
        agg = self._agg()
        VO.apply_overlay(agg, {"dm_store_cc": 1000.0, "dm_ext_cc": 100.0})
        assert (agg["t_credit"], agg["t_ext_cc"], agg["t_card_custom"]) == (900.0, 100.0, 0.0)
