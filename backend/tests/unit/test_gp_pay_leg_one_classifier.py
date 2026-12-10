"""A PROFIT FIGURE THAT RESTS ON UNDECLARED MONEY SAYS SO (§58.8).

Owner report 2026-12-09: *"The p&l , gross profit , account module numbers are totally differnt
when we check the net profit for tehse stores, back to the same argument, if the data is the same
all across why are the results different in different reports, check and fix"*.

MEASURED, read-only, house org October 2026, all 29 stores: the Gross Profit report published
+$340,102.98 of company profit for a month the books record as a $28,441.74 loss. $357,042.78 of
the payment feed's $480,351.96 — 74% — sat in the UNCLASSIFIED column, which `total_rev` counts as
margin.

THE CAUSE. The carrier RE-SPELLS every promotion type each quarter ("2026 Q4 Promo Upgrade"). The
org declared every quarter through 2026 Q2 and then stopped. The pay feed rules on the org's
DECLARATION ALONE — no twin inference, no keyword ladder — because its columns are terms of
`total_rev` and nothing may re-file cash without the owner's word (§58.5). THAT RULING STANDS and is
not what these tests change.

What nobody had stated is what happens when the declaration goes stale. The unclassified column IS
a term of `total_rev`, so the undeclared dollars were counted as margin with no cost against them,
in silence, for six weeks.

***A FIGURE THAT RESTS ON AN UNANSWERED QUESTION MUST SAY SO, IN THE SAME BREATH AS ITSELF.***
These tests pin that: the amount, the types, and the earlier-period type each one looks like, so the
owner is handed the declaration list rather than asked to find it. No column moves.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from app.modules.commcalc import carrier_dollar_class as cdc
from app.modules.commcalc import gp_report

# The org's declaration, exactly the live shape: every quarter through 2026 Q2 declared, Q3 and Q4
# missing. Keys are folded as §57 folds them.
DECL = {
    "2026 q1 promo upgrade": "Re-imbursement",
    "2026 q2 promo upgrade": "Re-imbursement",
    "2026 q2 promo pic offer": "Re-imbursement",
    "trade-in spiff": "Commission",
    "new activation bounty - month 1": "Commission",
}
UNDECLARED_RENAMED = "2026 Q4 Promo Upgrade"
CFG = cdc.default_config()


def _pay_column(payment_type, declarations=None, rules=None, cfg=None):
    """The column the PAY leg puts a dollar of `payment_type` in, through the engine itself."""
    rows = [{"business_address": "1 S 60th street", "payment_type": payment_type, "amount": 100.0}]
    out = gp_report.calc_gp_report(
        sales=[], pay_detail=rows, mi_rows=[], rep_commissions=[], expenses=[], catalog=[],
        store_mapping=[{"store_address": "1 S 60th street", "store_code": "B-60TH",
                        "is_active": True}],
        period="October 2026",
        pay_category_map=dict(declarations if declarations is not None else DECL),
        carrier_declarations=dict(declarations if declarations is not None else DECL),
        carrier_rules=rules, carrier_class_config=cfg or CFG)
    for r in out.get("store_rows") or []:
        if str(r.get("store")) == "1 S 60th street":
            return {c: round(float(r.get(c) or 0), 2) for c in cdc.GP_COLUMNS}
    return {}


class TestTheFixtureReallyPosesTheQuestion:
    """A premise check, so nothing below can pass for the wrong reason."""

    def test_the_renamed_type_is_genuinely_undeclared(self):
        assert cdc.declared_category(DECL, UNDECLARED_RENAMED) is None

    def test_and_its_earlier_twin_is_declared(self):
        twin = cdc.period_rename_twin(DECL, UNDECLARED_RENAMED, CFG)
        assert twin is not None
        assert twin[1] == "Re-imbursement"

    def test_so_the_two_entry_points_disagree_about_it(self):
        """This is the defect in one line: the question the pay leg used to ask answers 'nowhere'."""
        bare = cdc.gp_column_of_declared_category(
            cdc.declared_category(DECL, UNDECLARED_RENAMED), CFG)
        whole = cdc.gp_column_of_classification(
            cdc.classify(DECL, None, UNDECLARED_RENAMED, CFG), CFG)
        assert bare == cdc.GP_UNCLASSIFIED_COLUMN
        assert whole != bare


class TestTheRulingStands:
    """The pay feed still rules on the declaration alone. These are the guard rails on the fix:
    if a later change starts inferring here, these go red and the owner's ruling is heard from."""

    def test_an_undeclared_renamed_type_stays_unclassified(self):
        cols = _pay_column(UNDECLARED_RENAMED)
        assert cols[cdc.GP_UNCLASSIFIED_COLUMN] == 100.00

    def test_a_declared_type_is_placed_by_the_declaration(self):
        cols = _pay_column("2026 Q2 Promo Upgrade")
        assert cols[cdc.gp_column_of_declared_category("Re-imbursement", CFG)] == 100.00
        assert cols[cdc.GP_UNCLASSIFIED_COLUMN] == 0.00


class TestTheFigureSaysWhatItRestsOn:

    # AN ABSENT HOME IS A VERDICT, NOT A TRACEBACK. Against a tree that publishes none of this, a
    # bare `t["key"]` raises KeyError, which tells a reader the subject is broken without telling
    # them which claim failed. Every read below defaults to the value that states "nothing was
    # published", so the assertion itself reports the absence.
    ABSENT = {"net_profit_rests_on_unclassified": None, "net_profit_note": "<not published>",
              "net_profit_basis": "<not published>", "pay_unplaced_types": [],
              "net_profit_unclassified_by_producer": {"pay_detail": None,
                                                      "ma_carrier_income": None,
                                                      "on_a_store_row": None,
                                                      "not_on_any_store_row": None}}
    NO_COV = {"undeclared": [], "inferred": [], "undeclared_total": None, "balances": None}

    def _totals(self, rows, declarations=None):
        return {**self.ABSENT, **(self._run(rows, declarations).get("totals") or {})}

    def _cov(self, rows, declarations=None):
        return {**self.NO_COV,
                **(self._run(rows, declarations).get("pay_class_coverage") or {})}

    def _run(self, rows, declarations=None):
        return gp_report.calc_gp_report(
            sales=[], pay_detail=rows, mi_rows=[], rep_commissions=[], expenses=[], catalog=[],
            store_mapping=[{"store_address": "1 S 60th street", "store_code": "B-60TH",
                            "is_active": True}],
            period="October 2026",
            pay_category_map=dict(declarations if declarations is not None else DECL),
            carrier_declarations=dict(declarations if declarations is not None else DECL),
            carrier_rules=None, carrier_class_config=CFG)

    ROW = [{"business_address": "1 S 60th street", "payment_type": UNDECLARED_RENAMED,
            "amount": 26527.46}]

    def test_the_overstatement_is_published_as_a_figure(self):
        t = self._totals(self.ROW)
        assert t["net_profit_rests_on_unclassified"] == 26527.46

    def test_and_it_is_exactly_what_net_profit_carries(self):
        """Not an estimate of the overstatement — the overstatement. Remove the dollars and the
        figure moves by the same amount."""
        with_it = self._totals(self.ROW)
        without = self._run([])["totals"]
        assert round(with_it["net_profit"] - without["net_profit"], 2) == \
            with_it["net_profit_rests_on_unclassified"]

    def test_the_note_names_the_amount_and_the_count(self):
        t = self._totals(self.ROW)
        assert "26527.46" in t["net_profit_note"]
        assert "1 payment type" in t["net_profit_note"]

    def test_the_figure_is_decomposed_by_producer_because_the_column_has_two(self):
        """THE DEFECT THIS EXISTS FOR, found only by measuring every tenant. The unclassified
        column is fed by the payment feed AND by VidaPay/MA carrier income. On one tenant,
        October 2026, the whole $7,649.96 was the second one while the payment feed had nothing
        undeclared at all — so a note that blamed the declaration was simply wrong."""
        by = self._totals(self.ROW)["net_profit_unclassified_by_producer"]
        assert by["pay_detail"] == 26527.46
        assert by["ma_carrier_income"] == 0.00
        assert by["on_a_store_row"] == 26527.46

    def test_each_unplaced_type_carries_its_own_reason(self):
        types = self._totals(self.ROW)["pay_unplaced_types"]
        assert [t["payment_type"] for t in types] == [UNDECLARED_RENAMED]
        assert types[0]["reason"] == "this org has not declared this payment type"

    def test_a_declared_but_unplaceable_category_gets_the_OTHER_reason(self):
        """Declared and unplaced are two different facts, and conflating them is what made the
        first version of this note accuse the owner of not declaring something he had."""
        decl = dict(DECL, **{"strange money": "Not A Category Any Column Holds"})
        rows = [{"business_address": "1 S 60th street", "payment_type": "Strange Money",
                 "amount": 11.0}]
        t = self._totals(rows, declarations=decl)
        assert t["pay_unplaced_types"][0]["reason"].startswith("declared as ")
        assert t["net_profit_unclassified_by_producer"]["pay_detail"] == 11.00

    def test_the_undeclared_types_are_named_with_their_dollars(self):
        cov = self._cov(self.ROW)
        named = {u["payment_type"]: u["amount"] for u in cov["undeclared"]}
        assert named == {UNDECLARED_RENAMED: 26527.46}
        assert cov["undeclared_total"] == 26527.46

    def test_the_twin_each_type_looks_like_is_named_so_the_owner_need_not_hunt(self):
        cov = self._cov(self.ROW)
        inf = {i["payment_type"]: i["twin_of"] for i in cov["inferred"]}
        assert UNDECLARED_RENAMED in inf
        assert inf[UNDECLARED_RENAMED][1] == "Re-imbursement"

    def test_naming_the_twin_does_not_move_the_column(self):
        """The coverage block is advisory. The dollars stay unclassified until the owner declares."""
        out = self._run(self.ROW)
        row = [r for r in out["store_rows"] if str(r.get("store")) == "1 S 60th street"][0]
        assert round(float(row[cdc.GP_UNCLASSIFIED_COLUMN]), 2) == 26527.46
        assert round(float(row[cdc.gp_column_of_declared_category("Re-imbursement", CFG)]), 2) == 0.00

    def test_a_fully_declared_feed_says_so_rather_than_going_quiet(self):
        """Absence is reported, never left blank — a reader must be able to tell the difference
        between 'nothing undeclared' and 'nobody asked'."""
        rows = [{"business_address": "1 S 60th street", "payment_type": "2026 Q2 Promo Upgrade",
                 "amount": 500.0}]
        t = self._totals(rows)
        assert t["net_profit_rests_on_unclassified"] == 0.00
        assert "was placed in a money column" in t["net_profit_note"]
        assert "declaration covers every carrier payment type" in t["net_profit_note"]

    def test_the_basis_says_this_is_not_net_income(self):
        """The owner compared this figure with the P&L's and was right to expect them to agree.
        They answer different questions, and the payload now says which one this is."""
        t = self._totals(self.ROW)
        assert "NOT net income" in t["net_profit_basis"]
        assert "profit_by_store" in t["net_profit_basis"]

    def test_the_coverage_balances(self):
        """`tally`'s own arithmetic proof, asserted here so a row cannot escape a branch."""
        assert self._cov(self.ROW)["balances"] is True


class TestGrossProfitArithmeticIsUnchanged:
    """The reclassification moves which column a dollar is in. `net_profit`'s own formula is not
    touched here, and a reimbursement is margin-neutral by construction: `total_rev` carries it and
    `net_phone_cost` takes it straight back out."""

    def test_a_declared_reimbursement_dollar_is_margin_neutral(self):
        """Which is the whole reason the undeclared ones are so costly: declared, the same dollar
        changes profit by nothing; undeclared, it changes profit by all of itself."""
        rows = [{"business_address": "1 S 60th street", "payment_type": "2026 Q2 Promo Upgrade",
                 "amount": 26527.46}]
        out = gp_report.calc_gp_report(
            sales=[], pay_detail=rows, mi_rows=[], rep_commissions=[], expenses=[], catalog=[],
            store_mapping=[{"store_address": "1 S 60th street", "store_code": "B-60TH",
                            "is_active": True}],
            period="October 2026", pay_category_map=dict(DECL), carrier_declarations=dict(DECL),
            carrier_rules=None, carrier_class_config=CFG)
        row = [r for r in out["store_rows"] if str(r.get("store")) == "1 S 60th street"][0]
        assert round(float(row["net_profit"]), 2) == 0.00

    def test_whereas_unclassified_money_was_counted_as_margin(self):
        """Why the defect was worth $357,042.78: the column it fell into IS a term of total_rev."""
        rows = [{"business_address": "1 S 60th street", "payment_type": "Zzz Untranslatable 2 Line",
                 "amount": 26527.46}]
        out = gp_report.calc_gp_report(
            sales=[], pay_detail=rows, mi_rows=[], rep_commissions=[], expenses=[], catalog=[],
            store_mapping=[{"store_address": "1 S 60th street", "store_code": "B-60TH",
                            "is_active": True}],
            period="October 2026", pay_category_map=dict(DECL), carrier_declarations=dict(DECL),
            carrier_rules=None, carrier_class_config=CFG)
        row = [r for r in out["store_rows"] if str(r.get("store")) == "1 S 60th street"][0]
        assert round(float(row["net_profit"]), 2) == 26527.46
