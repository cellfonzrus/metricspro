"""THE KPI QUALIFICATION GATE — the pure rules, and that they hold for EVERY tenant (§COMMCALC-120).

OWNER DIRECTIVE 2026-12-11: *"selected kpis to be achieved at a certain level to even qualify to get
paid the commission , and once they qualify they will get their 50% 75% or 100% - this is applicable
to Cellfonz r us as kpi but the gate to qualify will apply to all as an option if any tenant wants to
use it"*.

These tests pin the decisions that are easy to invert by accident, each of which moves real money:

  · the gate is OFF until a tenant declares it, and a declaration is per-org and per-month;
  · a rep whose number never arrived does not quietly PASS (the house fail-closed posture);
  · an administrator's half-written declaration does not quietly COST a rep their month;
  · the gate CAPS the tier ladder, it never lifts it and never re-scores the KPI count;
  · and one tenant's declared vocabulary never resolves against another tenant's metrics.
"""
import pytest

from app.modules.commcalc import boost_terms as bt
from app.modules.commcalc import kpi_failing as kf
from app.modules.commcalc import kpi_gate as kg

#: Three tenants, because a feature that works for one is not finished (owner directive 2026-10-30).
ORG_HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "ba084e25-adcf-4d4d-9cc5-d3728775513f"
ORG_C = "c1d2e3f4-5a6b-7c8d-9e0f-112233445566"

#: each tenant's OWN scored metrics — the house built-ins, and two tenants with their own words
DEFS = {ORG_HOUSE: kf.BUILTIN_KPI_DEFS,
        ORG_B: (("zulu", "Zulu", "kpi_zulu_target", 90), ("twp", "TWP", "kpi_twp_target", 50)),
        ORG_C: (("unlockhealth", "Unlock health check", "kpi_unlockhealth_target", 95),)}


def _on(**kw):
    return kg.policy({kg.COL_ENABLED: True, **kw})


# ── OFF UNTIL DECLARED ───────────────────────────────────────────────────────────────────────────

def test_the_gate_does_not_apply_to_a_tenant_that_has_not_declared_it():
    for cfg in ({}, {"upgrade_flat": 0}, {kg.COL_ENABLED: False},
                {kg.COL_METRICS: [{"metric_key": "atu", "threshold": 99}]}):
        v = kg.verdict(kg.policy(cfg), {"atu": 1.0}, {"atu": 55.0}, kf.BUILTIN_KPI_DEFS)
        assert v["applies"] is False
        assert kg.gated_tier(0.75, v) == 0.75


def test_a_declaration_is_per_org_and_carried_forward_never_backward():
    rows = [{"org_id": ORG_HOUSE, "period": "January 2027", kg.COL_ENABLED: True,
             kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60}]},
            {"org_id": ORG_B, "period": "January 2027", "upgrade_flat": 0}]
    gated = lambda org, period: kg.policy(bt.config_in_force(rows, org, period)["config"])["enabled"]
    assert gated(ORG_HOUSE, "January 2027") is True
    assert gated(ORG_HOUSE, "June 2027") is True        # inherited, not re-declared every month
    assert gated(ORG_HOUSE, "December 2026") is False   # never applied to a closed month
    assert gated(ORG_B, "January 2027") is False        # another tenant's declaration is not theirs
    assert gated(ORG_C, "January 2027") is False        # and a tenant with no row at all is untouched


# ── THE TWO KINDS OF "CANNOT ANSWER" PULL IN OPPOSITE DIRECTIONS ─────────────────────────────────

def test_a_rep_whose_number_never_arrived_fails_closed():
    pol = _on(**{kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60}]})
    v = kg.verdict(pol, {"atu": None}, {"atu": 55.0}, kf.BUILTIN_KPI_DEFS)
    assert v["qualified"] is False and v["unmeasured"] == ("atu",)
    assert kg.gated_tier(1.0, v) == 0.0
    assert "was not measured" in v["reason"]


def test_but_a_tenant_may_declare_that_an_unmeasured_qualifier_is_skipped():
    pol = _on(**{kg.COL_UNMEASURED: "skip",
                 kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60}]})
    v = kg.verdict(pol, {"atu": None}, {"atu": 55.0}, kf.BUILTIN_KPI_DEFS)
    assert v["qualified"] is True and v["unmeasured"] == ("atu",)
    assert kg.gated_tier(1.0, v) == 1.0


def test_an_unrecognised_posture_is_not_obeyed():
    assert kg.resolve_posture("ignore") == kg.UNMEASURED_BLOCK
    assert kg.resolve_posture("SKIP") == kg.UNMEASURED_SKIP


@pytest.mark.parametrize("metrics", [[], [{"threshold": 5}],
                                     [{"metric_key": "nothing_declared", "threshold": 5}],
                                     [{"metric_key": "tmr3"}]])
def test_an_unfinished_declaration_never_costs_a_rep_their_month(metrics):
    # empty, malformed, a metric this tenant does not score on, and one with neither level nor target
    v = kg.verdict(_on(**{kg.COL_METRICS: metrics}), {"tmr3": 1.0}, {"atu": 55.0},
                   kf.BUILTIN_KPI_DEFS)
    assert v["incomplete"] is True and v["qualified"] is None
    assert kg.gated_tier(1.0, v) == 1.0 and kg.gated_tier(0.5, v) == 0.5
    assert v["reason"]          # and it SAYS what an administrator has left to finish


# ── IT CAPS THE LADDER; IT NEVER LIFTS IT ────────────────────────────────────────────────────────

def test_a_missed_gate_pays_the_declared_floor_and_never_more_than_the_ladder():
    pol = _on(**{kg.COL_FLOOR: 0.75, kg.COL_METRICS: [{"metric_key": "atu", "threshold": 99}]})
    v = kg.verdict(pol, {"atu": 10.0}, {"atu": 55.0}, kf.BUILTIN_KPI_DEFS)
    assert v["qualified"] is False
    assert kg.gated_tier(1.0, v) == 0.75     # the declared floor
    assert kg.gated_tier(0.5, v) == 0.5      # never lifts a rep the ladder put lower


def test_the_default_floor_is_nothing_which_is_the_plain_reading_of_the_directive():
    v = kg.verdict(_on(**{kg.COL_METRICS: [{"metric_key": "atu", "threshold": 99}]}),
                   {"atu": 10.0}, {"atu": 55.0}, kf.BUILTIN_KPI_DEFS)
    assert kg.gated_tier(1.0, v) == 0.0


def test_a_qualifier_with_no_level_means_clear_that_kpis_own_target():
    v = kg.verdict(_on(**{kg.COL_METRICS: [{"metric_key": "atu"}]}),
                   {"atu": 56.0}, {"atu": 55.0}, kf.BUILTIN_KPI_DEFS)
    assert v["qualified"] is True
    assert v["rows"][0]["threshold"] == 55.0
    assert v["rows"][0]["threshold_source"] == kg.THRESHOLD_TARGET


# ── EVERY TENANT, ON ITS OWN WORDS ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("org", [ORG_HOUSE, ORG_B, ORG_C])
def test_each_tenant_is_gated_on_its_own_declared_metrics(org):
    key = DEFS[org][0][0]
    pol = _on(**{kg.COL_METRICS: [{"metric_key": key, "threshold": 10}]})
    mine = kg.verdict(pol, {key: 11.0}, {key: 10.0}, DEFS[org])
    assert mine["qualified"] is True, (org, key)
    # the SAME declaration against another tenant's metric set is an unfinished declaration there,
    # and it withholds nothing — one tenant's vocabulary never resolves against another's
    for other in (o for o in DEFS if o != org):
        theirs = kg.verdict(pol, {key: 11.0}, {}, DEFS[other])
        assert theirs["incomplete"] is True, (org, other, key)
        assert kg.gated_tier(1.0, theirs) == 1.0


def test_a_tenant_that_declares_nothing_identifies_nothing_and_the_surface_says_so():
    # owner directive 2026-10-30: nothing declared means nothing identified, never a silent fall back
    # to another tenant's words
    v = kg.verdict(_on(**{kg.COL_METRICS: [{"metric_key": "unlockhealth", "threshold": 95}]}),
                   {"unlockhealth": 99.0}, {}, ())
    assert v["incomplete"] is True and "unlockhealth" in v["reason"]


# ── THE ROW THE MONEY IS WRITTEN ON ──────────────────────────────────────────────────────────────

def test_a_row_the_gate_never_touched_scales_a_plan_payout_by_one():
    assert kg.row_multiplier({}) == 1.0
    assert kg.row_multiplier(None) == 1.0
    assert kg.row_multiplier({"tier": 0.5}) == 1.0
    assert kg.row_multiplier({kg.ROW_QUALIFIED: True, kg.ROW_MULTIPLIER: 0.0}) == 1.0
    assert kg.row_multiplier({kg.ROW_QUALIFIED: None, kg.ROW_MULTIPLIER: 0.0}) == 1.0
    assert kg.row_multiplier({kg.ROW_QUALIFIED: False, kg.ROW_MULTIPLIER: 0.5}) == 0.5


def test_the_stamp_is_written_only_when_the_gate_applies():
    row = {"tier": 1.0}
    kg.stamp(row, kg.verdict(kg.policy({})))
    assert all(f not in row for f in kg.ROW_FIELDS)
    kg.stamp(row, kg.verdict(_on(**{kg.COL_METRICS: [{"metric_key": "atu", "threshold": 99}]}),
                             {"atu": 1.0}, {"atu": 55.0}, kf.BUILTIN_KPI_DEFS))
    assert row[kg.ROW_QUALIFIED] is False and row[kg.ROW_MULTIPLIER] == 0.0
    assert row[kg.ROW_DETAIL]["failed"] == ["atu"] and kg.sentence(row)


def test_the_record_waits_for_its_migration_but_the_money_does_not():
    row = {"tier": 0.0, "total_payout": 0.0}
    kg.stamp(row, kg.verdict(_on(**{kg.COL_METRICS: [{"metric_key": "atu", "threshold": 99}]}),
                             {"atu": 1.0}, {"atu": 55.0}, kf.BUILTIN_KPI_DEFS))
    kg.drop_unsupported_fields([row], {f: False for f in kg.ROW_FIELDS})
    assert all(f not in row for f in kg.ROW_FIELDS)
    assert row["tier"] == 0.0 and row["total_payout"] == 0.0
