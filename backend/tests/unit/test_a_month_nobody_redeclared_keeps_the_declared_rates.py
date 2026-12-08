"""Unit: which `commcalc.payout_config` row governs a month (index §COMMCALC-107).

Cellfonz R Us declared `upgrade_flat = 0` in six months of 2026 and never re-declared it for
November, which has no row at all. Reading only the exact month therefore PAID November at the house
code default of $20/upgrade — $9,420.00 on 471 acts (measured live 2026-12-08). `config_in_force` is
the one home for the carry-forward; these are the cases the pay engine's answer turns on.

The harness `backend/harness_payout_config_in_force.py` carries the full grid; this file is the
project-standard unit layer over the same home, including the two tenant shapes a feature must work
for (owner directive 2026-10-30).
"""
import pytest

from app.modules.commcalc import boost_terms as bt

CELLFONZ = "00000000-0000-0000-0000-000000000001"
LUXELINK = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"

# The live rows, measured 2026-12-08 (every payout_config row in the database).
LIVE = [
    {"org_id": CELLFONZ, "period": "March 2026", "upgrade_flat": 0, "trade_in_spiff": 20},
    {"org_id": CELLFONZ, "period": "April 2026", "upgrade_flat": 0, "trade_in_spiff": 20},
    {"org_id": CELLFONZ, "period": "May 2026", "upgrade_flat": 5, "trade_in_spiff": 20},
    {"org_id": CELLFONZ, "period": "June 2026", "upgrade_flat": 0, "trade_in_spiff": 5},
    {"org_id": CELLFONZ, "period": "July 2026", "upgrade_flat": 0, "trade_in_spiff": 5},
    {"org_id": CELLFONZ, "period": "August 2026", "upgrade_flat": 0, "trade_in_spiff": 5},
    {"org_id": CELLFONZ, "period": "September 2026", "upgrade_flat": 0, "trade_in_spiff": 5},
    {"org_id": CELLFONZ, "period": "October 2026", "upgrade_flat": 0, "premium_flat": 5,
     "byod_flat": 3, "trade_in_spiff": 5, "acima_spiff": 25, "acc_rate": 0.1,
     "setup_fee_rate": 0.1, "tier_100_min_kpis": 7, "tier_75_min_kpis": 5},
]


def test_november_pays_the_declared_zero_not_the_house_twenty():
    answer = bt.config_in_force(LIVE, CELLFONZ, "November 2026")
    assert answer["basis"] == bt.IN_FORCE_INHERITED
    assert answer["declared_in"] == "October 2026"
    terms = bt.resolve_terms(answer["config"])
    assert terms["upgrade_flat"] == 0
    assert terms["trade_in_spiff"] == 5
    assert 471 * terms["upgrade_flat"] == 0       # the 471 November upgrade acts


def test_december_and_the_year_boundary_inherit_too():
    for p in ("December 2026", "January 2027", "2027-03"):
        assert bt.config_in_force(LIVE, CELLFONZ, p)["declared_in"] == "October 2026"


def test_a_month_with_its_own_row_still_wins():
    answer = bt.config_in_force(LIVE, CELLFONZ, "May 2026")
    assert answer["basis"] == bt.IN_FORCE_EXACT
    assert bt.resolve_terms(answer["config"])["upgrade_flat"] == 5


@pytest.mark.parametrize("spelling", ["May 2026", "2026-05", "2026-5", "may 2026"])
def test_an_exact_row_is_found_under_every_period_spelling(spelling):
    assert bt.config_in_force(LIVE, CELLFONZ, spelling)["declared_in"] == "May 2026"


def test_a_month_earlier_than_every_row_keeps_the_house_defaults():
    answer = bt.config_in_force(LIVE, CELLFONZ, "February 2026")
    assert answer["basis"] == bt.IN_FORCE_NONE
    assert answer["config"] == {}
    assert bt.resolve_terms(answer["config"]) == bt.resolve_terms({})


def test_a_tenant_that_declared_nothing_reads_exactly_the_defaults():
    """Luxelink / Vzone / NY LOGISTICS hold ZERO rows — byte-identical to before this existed."""
    answer = bt.config_in_force(LIVE, LUXELINK, "November 2026")
    assert (answer["basis"], answer["config"], answer["declared_in"]) == (
        bt.IN_FORCE_NONE, {}, None)
    assert bt.resolve_terms(answer["config"])["upgrade_flat"] == bt.DEFAULTS["upgrade_flat"]


def test_one_tenants_declaration_is_never_carried_into_anothers_read():
    mixed = LIVE + [{"org_id": LUXELINK, "period": "November 2026", "upgrade_flat": 99}]
    assert bt.config_in_force(mixed, CELLFONZ, "November 2026")["config"]["upgrade_flat"] == 0
    assert bt.config_in_force(mixed, LUXELINK, "November 2026")["config"]["upgrade_flat"] == 99
    # A row with no org_id belongs to nobody.
    assert bt.config_in_force([{"period": "October 2026", "upgrade_flat": 42}],
                              CELLFONZ, "November 2026")["config"] == {}


@pytest.mark.parametrize("no_year", ["november", "Nov", "sept"])
def test_a_month_name_with_no_year_is_refused_not_ordered(no_year):
    answer = bt.config_in_force(LIVE, CELLFONZ, no_year)
    assert answer["basis"] == bt.IN_FORCE_REFUSED
    assert answer["config"] == {}
    assert "names a month but no year" in answer["refusal"]


@pytest.mark.parametrize("not_a_period", ["Q3", "", None, "FY26"])
def test_a_string_that_is_not_a_month_is_left_alone(not_a_period):
    answer = bt.config_in_force(LIVE, CELLFONZ, not_a_period)
    assert (answer["basis"], answer["config"], answer["refusal"]) == (bt.IN_FORCE_NONE, {}, "")


def test_both_stored_spellings_of_one_month_resolve_deterministically():
    dupes = [{"org_id": CELLFONZ, "period": "2026-11", "upgrade_flat": 1},
             {"org_id": CELLFONZ, "period": "November 2026", "upgrade_flat": 2}]
    for rows in (dupes, list(reversed(dupes))):
        assert bt.config_in_force(rows, CELLFONZ, "November 2026")["config"]["upgrade_flat"] == 2


def test_the_governing_row_is_a_copy_and_cannot_be_mutated_by_a_caller():
    answer = bt.config_in_force(LIVE, CELLFONZ, "November 2026")
    answer["config"]["upgrade_flat"] = 999
    assert bt.config_in_force(LIVE, CELLFONZ, "November 2026")["config"]["upgrade_flat"] == 0
