"""The generalized Manager report filter — the PURE half (owner directive 2026-12-14).

Every test here is DB-free. The questions it pins:
  * a pick NARROWS and can never widen, and an EMPTY bound is exhaustive rather than absent
  * coverage is the ASSIGNMENT, so a person with no assignment row is not offered
  * one store counted once however many ways the tenant spells it
  * nothing declared means nothing identified, and the surface SAYS so
  * a store no assignment reaches is REPORTED, never hidden
"""

from app.core import manager_filter as mf


# ── narrow_to_bound — the bound/pick split ────────────────────────────────────────────────────

def test_unbounded_bound_keeps_every_key():
    assert mf.narrow_to_bound(["B-1", "B-2"], None) == ["B-1", "B-2"]


def test_empty_bound_is_exhaustive_and_keeps_nothing():
    # THE TRAP: an empty set is falsy. "May read nothing" must not read as "asked for nothing".
    assert mf.narrow_to_bound(["B-1", "B-2"], []) == []
    assert mf.narrow_to_bound(["B-1"], set()) == []


def test_bound_narrows_and_never_widens():
    assert mf.narrow_to_bound(["B-1", "B-2", "B-3"], ["B-2", "B-9"]) == ["B-2"]


def test_comparison_folds_case_and_whitespace():
    assert mf.narrow_to_bound([" b-1115 "], ["B-1115"]) == ["b-1115"]


def test_one_store_counted_once_however_it_is_spelled():
    assert mf.narrow_to_bound(["B-1", "b-1", "B-1 "], None) == ["B-1"]


# ── manager_entry / manager_entries ───────────────────────────────────────────────────────────

def test_entry_carries_the_bounded_sets_and_their_counts():
    e = mf.manager_entry(employee_id="E007", name="Ismail", title="Market Manager",
                         store_keys=["B-1", "B-2"], people=["Ana", "Bo"],
                         bound_store_keys=["B-1"])
    assert e["id"] == "E007" and e["label"] == "Ismail" and e["sublabel"] == "Market Manager"
    assert e["stores"] == ["B-1"] and e["store_count"] == 1
    assert e["reps"] == ["Ana", "Bo"] and e["rep_count"] == 2


def test_an_unnamed_manager_is_still_offered_under_their_id():
    e = mf.manager_entry(employee_id="E180", name="", store_keys=["S1"])
    assert e["label"] == "E180"


def test_a_manager_outside_the_bound_is_not_offered():
    rows = [{"employee_id": "E1", "name": "In", "stores": ["B-1"], "people": []},
            {"employee_id": "E2", "name": "Out", "stores": ["B-9"], "people": []}]
    got = mf.manager_entries(rows, bound_store_keys=["B-1"])
    assert [e["id"] for e in got] == ["E1"]


def test_a_manager_with_no_coverage_at_all_is_not_offered():
    rows = [{"employee_id": "E130", "name": "Rajiv", "stores": [], "people": []}]
    assert mf.manager_entries(rows) == []


def test_entries_are_ordered_by_the_label_the_reader_sees():
    rows = [{"employee_id": "E2", "name": "Zoe", "stores": ["S"]},
            {"employee_id": "E1", "name": "Ana", "stores": ["S"]}]
    assert [e["label"] for e in mf.manager_entries(rows)] == ["Ana", "Zoe"]


def test_nothing_declared_means_nothing_identified():
    assert mf.manager_entries([]) == []
    assert mf.manager_entries(None) == []


# ── unreached_store_keys — the org-tree gap is reported ───────────────────────────────────────

def test_stores_no_assignment_reaches_are_reported():
    entries = mf.manager_entries([{"employee_id": "E1", "name": "A", "stores": ["B-1", "B-2"]}])
    assert mf.unreached_store_keys(entries, ["B-1", "B-2", "PA-1", "PA-2"]) == ["PA-1", "PA-2"]


def test_a_fully_covered_roster_reports_no_gap():
    entries = mf.manager_entries([{"employee_id": "E1", "name": "A", "stores": ["B-1"]}])
    assert mf.unreached_store_keys(entries, ["b-1"]) == []


def test_the_note_names_the_setup_step_rather_than_leaving_a_blank_control():
    assert "administrator" in mf.COVERAGE_NONE_NOTE.lower()


# ── store_count counts PHYSICAL STORES, never spellings ───────────────────────────────────────
# Live, 19 house stores reach this platform as 39 spellings (code + address). A dropdown reading
# "39 stores" for a manager of 19 is a figure the reader carries away and acts on.

def test_one_physical_store_is_counted_once_across_its_spellings():
    e = mf.manager_entry(employee_id="E1", store_keys=["B-1", "1 Main St"],
                         store_groups=[["B-1", "1 Main St"]])
    assert e["store_count"] == 1 and e["stores"] == ["1 Main St", "B-1"]


def test_two_stores_count_two():
    e = mf.manager_entry(employee_id="E1", store_keys=["B-1", "1 Main St", "B-2"],
                         store_groups=[["B-1", "1 Main St"], ["B-2"]])
    assert e["store_count"] == 2


def test_a_store_bounded_away_stops_being_counted():
    e = mf.manager_entry(employee_id="E1", store_keys=["B-1", "1 Main St", "B-2"],
                         store_groups=[["B-1", "1 Main St"], ["B-2"]],
                         bound_store_keys=["B-2"])
    assert e["store_count"] == 1 and e["stores"] == ["B-2"]


def test_without_groups_each_key_is_its_own_store():
    assert mf.manager_entry(employee_id="E1", store_keys=["B-1", "B-2"])["store_count"] == 2
