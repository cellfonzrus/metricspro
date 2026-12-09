"""Unit: the pure productivity layer — the hours BASIS, the people fold, and the rates (§COMMCALC-114).

OWNER, 2026-12-09: *"i need a productivity report per hour the employee has been schduled and their
assigned targets vs what they have achieved and a stack ranker for all companies"*.

These are the assertions the standard pytest job carries. The full DB-free PROOF of the same module,
with its cross-tenant section, its source-text locks and its armed negative control, is
`backend/harness_rep_productivity_rank.py`, which runs in CI beside it.
"""
import pytest

from app.modules.commcalc import productivity as P
from app.modules.commcalc import proportional_split as PS

CELLS = {
    ("S1", "A"): {"store_label": "One", "market": "M", "rep_label": "A Person", "boxes": 60.0,
                  "acc_sales": 3000.0},
    ("S1", "B"): {"store_label": "One", "market": "M", "rep_label": "B Person", "boxes": 4.0,
                  "acc_sales": 220.0},
    ("S1", "C"): {"store_label": "One", "market": "M", "rep_label": "C Person", "boxes": 9.0,
                  "acc_sales": 400.0},
}
SCHED = {("S1", "A"): 255.0, ("S1", "B"): 11.0}      # C has NO row: unknown, not zero


def _rep(payload, key):
    return [r for s in payload["stores"] for r in s["reps"] if r["rep_key"] == key][0]


def test_the_basis_is_required_and_validated():
    with pytest.raises(TypeError):
        P.compute_productivity(CELLS, SCHED)
    with pytest.raises(ValueError):
        P.compute_productivity(CELLS, SCHED, hours_basis="guess")


def test_the_basis_reaches_the_payload_every_store_row_and_every_person_row():
    out = P.compute_productivity(CELLS, SCHED, hours_basis=P.HOURS_BASIS_SCHEDULED)
    assert out["hours_basis"] == "scheduled"
    assert "shifts" in out["hours_basis_source"]
    assert out["totals"]["hours_basis"] == "scheduled"
    assert all(s["hours_basis"] == "scheduled" for s in out["stores"])
    assert all(r["hours_basis"] == "scheduled" for s in out["stores"] for r in s["reps"])


def test_an_absent_hours_row_is_unknown_and_named_never_a_rate_of_zero():
    out = P.compute_productivity(CELLS, SCHED, hours_basis=P.HOURS_BASIS_SCHEDULED)
    c = _rep(out, "C")
    assert c["hours"] is None
    assert c["boxes_per_hr"] is None and c["acc_per_hr"] is None and c["boxes_index"] is None
    assert c["hours_measured"] is False
    assert c["hours_reason"] == PS.NOT_MEASURED_NO_PERSON_HOURS
    assert "C Person" in {u["rep"] for u in out["hours_unmeasured"]}
    assert out["stores"][0]["store_hours"] == pytest.approx(266.0), "an absent row adds no hours"


def test_a_measured_zero_hour_row_is_measured_and_still_gets_no_rate():
    out = P.compute_productivity({("Z", "A"): {"store_label": "Z", "rep_label": "A", "boxes": 1.0,
                                               "acc_sales": 1.0}},
                                 {("Z", "A"): 0.0}, hours_basis=P.HOURS_BASIS_SCHEDULED)
    r = out["stores"][0]["reps"][0]
    assert r["hours"] == 0.0 and r["hours_measured"] is True
    assert r["boxes_per_hr"] is None, "dividing by zero is not a low rate"
    assert out["hours_unmeasured"] == [], "it was measured, so it is not reported as unmeasured"


def test_every_catalog_source_declares_how_it_folds():
    assert P.unfolded_sources() == ()
    with pytest.raises(ValueError):
        P.fold_rule("a_source_nobody_declared")


def test_the_same_person_fold_is_required():
    with pytest.raises(ValueError):
        P.fold_to_people({"A": {}}, None)
    with pytest.raises(ValueError):
        P.fold_store_keys(CELLS, SCHED, None)


def test_a_rate_is_rederived_from_the_summed_parts_and_never_averaged():
    rows = {
        "ONE": {"boxes": 10.0, "acc_sales": 500.0, "scheduled_hours": 40.0, "_label": "One",
                "_stores": ["First"], "_market": "M"},
        "TWO": {"boxes": 6.0, "acc_sales": 100.0, "scheduled_hours": 17.0, "_label": "Two",
                "_stores": ["Second"], "_market": "M"},
    }
    people, folded = P.fold_to_people(rows, lambda k: "ONE")
    cell = people["ONE"]
    assert cell["boxes"] == 16.0 and cell["scheduled_hours"] == 57.0
    assert cell["boxes_per_sched_hour"] == pytest.approx(round(16.0 / 57.0, 3))
    averaged = (round(10.0 / 40.0, 3) + round(6.0 / 17.0, 3)) / 2
    assert cell["boxes_per_sched_hour"] != pytest.approx(averaged)
    assert cell["_spellings"] == ["One", "Two"] and folded["ONE"] == ["ONE", "TWO"]


def test_a_person_folds_at_the_store_grain_too():
    cells = dict(CELLS)
    cells[("S1", "A2")] = {"store_label": "One", "market": "M", "rep_label": "A Person (alt)",
                           "boxes": 5.0, "acc_sales": 100.0}
    sched = dict(SCHED)
    sched[("S1", "A2")] = 20.0
    folded_cells, folded_hours = P.fold_store_keys(cells, sched,
                                                  lambda k: "A" if str(k).startswith("A") else k)
    assert ("S1", "A2") not in folded_cells
    assert folded_cells[("S1", "A")]["boxes"] == 65.0
    assert folded_hours[("S1", "A")] == 275.0
    assert folded_cells[("S1", "A")]["rep_spelling_count"] == 2


def test_attainment_is_against_the_persons_own_goal():
    rows = {
        "HEAVY": {"person_target_activations": 96.0, "person_achieved_activations": 48.0,
                  "_label": "Heavy", "_stores": [], "_market": ""},
        "LIGHT": {"person_target_activations": 4.0, "person_achieved_activations": 4.0,
                  "_label": "Light", "_stores": [], "_market": ""},
        "NONE": {"person_target_activations": None, "person_achieved_activations": 5.0,
                 "_label": "None", "_stores": [], "_market": ""},
    }
    people, _ = P.fold_to_people(rows, lambda k: k)
    assert people["HEAVY"]["target_attainment_activations"] == 50.0
    assert people["LIGHT"]["target_attainment_activations"] == 100.0
    assert (people["HEAVY"]["target_attainment_activations"]
            != people["LIGHT"]["target_attainment_activations"]), (
        "two reps of one store must not read the same attainment")
    assert people["NONE"]["target_attainment_activations"] is None, "no goal is not 0%"
    assert people["NONE"]["person_achieved_activations"] == 5.0, "the sale still happened"


def test_a_rank_carries_the_figures_a_reader_needs_beside_the_score():
    rows = {"ONE": {"boxes": 10.0, "scheduled_hours": 40.0, "person_targets": {"activations": 5},
                    "person_achieved": {"activations": 3}, "person_target_basis": P.MEASURED,
                    "_label": "One", "_stores": ["First"], "_market": "M"}}
    # The RATES are derived ONCE, by the producer's own one implementation — the ranker scores what
    # it is handed and divides nothing itself.
    P.derive_rates(rows["ONE"])
    rank = P.compute_rankings(P.resolve_registry([]), rows)
    row = rank["rows"][0]
    assert row["values"]["boxes_per_sched_hour"] == pytest.approx(0.25)
    assert row["person_targets"] == {"activations": 5}
    assert row["person_achieved"] == {"activations": 3}
    assert row["target_basis"] == P.MEASURED


def test_the_scheduled_hour_rate_and_the_persons_target_are_ranked_by_default():
    """No org row seeded: the code defaults carry the owner's two asks for every tenant."""
    srcs = {i["source_key"] for i in P.resolve_registry([]) if i["count_in_stack_ranker"]}
    assert {"boxes_per_sched_hour", "acc_per_sched_hour", "target_attainment_activations",
            "target_attainment_accessories"} <= srcs
