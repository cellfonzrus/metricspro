"""THE PARTS OF A LABOUR FIGURE FOOT TO IT, AND THEY NAME PEOPLE (index §STOREOPS-20).

Owner 2026-12-16: *"what is the break up of the salary for lincoln heights for november, it shows
6884 … the salaries should have a brakdown if it is clicked on it to get the full details"*.

RED FIRST, every assertion here, against a tree with no `storeops/labour_parts`.

The invariant this file exists to hold: a per-store labour figure is accumulated from per-(store,
person) contributions, so **the parts the drill-down shows are the same additions the figure was
made of** — never a second derivation that re-reads shifts and lands a cent away (the duplicate
defect the index rules forbid, and the class [[one-labour-authority-gp-vs-pl]] already cost us).
"""
import pytest

from app.modules.storeops import labour_parts as LP


def test_a_part_is_recorded_against_a_store_and_a_person():
    parts = {}
    LP.add(parts, "B-1", "e1", hours=8.0, amount=160.0, basis="clock")
    LP.add(parts, "B-1", "e1", hours=4.0, amount=80.0, basis="schedule")
    LP.add(parts, "B-1", "e2", hours=5.0, amount=50.0, basis="clock")
    cell = parts[("B-1", "e1")]
    assert cell["hours"] == pytest.approx(12.0)
    assert cell["amount"] == pytest.approx(240.0)
    # The basis words are TALLIED, not overwritten — a mixed month must be able to say so.
    assert cell["by_basis"] == {"clock": pytest.approx(8.0), "schedule": pytest.approx(4.0)}
    assert set(parts) == {("B-1", "e1"), ("B-1", "e2")}


def test_the_parts_foot_to_the_store_figure():
    parts = {}
    LP.add(parts, "B-1", "e1", hours=8.0, amount=160.0)
    LP.add(parts, "B-1", "e2", hours=5.0, amount=50.0)
    LP.add(parts, "B-2", "e1", hours=2.0, amount=40.0)
    assert LP.totals(parts) == {
        "B-1": {"hours": 13.0, "amount": 210.0, "unpriced_hours": 0.0},
        "B-2": {"hours": 2.0, "amount": 40.0, "unpriced_hours": 0.0}}
    by_store = {"B-1": {"store_code": "B-1", "hours": 13.0, "amount": 210.0},
                "B-2": {"store_code": "B-2", "hours": 2.0, "amount": 40.0}}
    assert LP.foots(parts, by_store)["ok"] is True


def test_a_figure_the_parts_do_not_explain_says_so_rather_than_looking_complete():
    """A DRILL-DOWN THAT SILENTLY EXPLAINS LESS THAN THE FIGURE IS WORSE THAN NONE: the reader adds
    the rows up, gets a different number, and reports the figure as wrong."""
    parts = {}
    LP.add(parts, "B-1", "e1", hours=8.0, amount=160.0)
    by_store = {"B-1": {"store_code": "B-1", "hours": 8.0, "amount": 200.0}}
    v = LP.foots(parts, by_store)
    assert v["ok"] is False
    assert v["unexplained"]["B-1"] == pytest.approx(40.0)


def test_replace_sets_a_persons_contribution_rather_than_adding_to_it():
    """The salary override REPLACES a salaried person's hourly contribution with their derived
    salary share. The parts must move with it, in the same pass, or the drill-down would still
    show the hourly dollars the figure no longer contains."""
    parts = {}
    LP.add(parts, "B-1", "e1", hours=10.0, amount=200.0, basis="schedule")
    LP.replace_amount(parts, "B-1", "e1", 1_250.0, basis="salary")
    cell = parts[("B-1", "e1")]
    assert cell["amount"] == pytest.approx(1250.0)
    assert cell["hours"] == pytest.approx(10.0)      # hours stay the hourly-basis figure
    assert cell["basis_of_amount"] == "salary"


def test_rows_for_store_names_the_person_and_their_rate_and_never_invents_one():
    parts = {}
    LP.add(parts, "B-1", "e1", hours=10.0, amount=200.0, basis="clock")
    LP.add(parts, "B-1", "e9", hours=1.0, amount=0.0, basis="schedule")
    rows = LP.rows_for_store(parts, "B-1",
                             names={"e1": "A Person"}, rates={"e1": 20.0})
    by_id = {r["employee_id"]: r for r in rows}
    assert by_id["e1"]["name"] == "A Person"
    assert by_id["e1"]["pay_rate"] == pytest.approx(20.0)
    assert by_id["e1"]["hours"] == pytest.approx(10.0)
    assert by_id["e1"]["amount"] == pytest.approx(200.0)
    # A person the roster does not name is NAMED AS UNKNOWN, never dropped and never given
    # somebody else's name: the dollars are in the figure either way.
    assert by_id["e9"]["name"] is None
    assert by_id["e9"]["pay_rate"] is None
    # Biggest contribution first, so the reader sees what the figure mostly is.
    assert [r["employee_id"] for r in rows] == ["e1", "e9"]


def test_money_is_withheld_not_zeroed_for_a_caller_who_may_not_see_pay():
    """ABSENCE IS NEVER ZERO — a withheld salary must not read as "this person earned nothing"."""
    parts = {}
    LP.add(parts, "B-1", "e1", hours=10.0, amount=200.0)
    rows = LP.rows_for_store(parts, "B-1", can_see_pay=False)
    assert rows[0]["hours"] == pytest.approx(10.0)
    assert rows[0]["amount"] is None
    assert rows[0]["pay_rate"] is None
    assert rows[0]["withheld"] is True


def test_pay_belonging_to_no_store_keeps_its_own_key():
    """`labour_cost.is_unattributed` is the one home for "this pay belongs to no store"; parts
    DEREFERENCE it rather than re-spelling the sentinel."""
    from app.modules.storeops import labour_cost as LC
    parts = {}
    LP.add(parts, "", "e1", hours=0.0, amount=6500.0)
    LP.add(parts, "Unassigned", "e2", hours=0.0, amount=100.0)
    t = LP.totals(parts)
    assert set(t) == {LP.NO_STORE}
    assert t[LP.NO_STORE]["amount"] == pytest.approx(6600.0)
    assert LC.is_unattributed(LP.NO_STORE) is True


def test_the_ledger_is_db_free():
    """No import of fastapi, supabase or app.core.database may appear in this module — it is pure
    arithmetic the proofs run without a database.

    Asked of the PARSED IMPORTS, not of the source text: a check that greps prose is answered by its
    own docstring ([[a-lock-that-reads-prose-is-not-a-lock]])."""
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(LP))
    seen = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            seen.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            seen.add(node.module or "")
            seen.update(f"{node.module or ''}.{a.name}" for a in node.names)
    joined = " ".join(sorted(seen))
    for forbidden in ("fastapi", "supabase", "app.core.database", "psycopg"):
        assert forbidden not in joined, f"{forbidden} reachable via {joined}"


def test_hours_with_no_rate_are_counted_and_SAID_not_costed_at_zero_in_silence():
    """OWNER REPORT 2026-12-16: NY stores read low because people with no pay rate on file worked
    real hours and were multiplied by zero. The hours still count; the SILENCE is the defect."""
    parts = {}
    LP.add(parts, "B-1", "priced", hours=100.0, amount=1700.0, basis="clock")
    LP.add(parts, "B-1", "norate", hours=188.25, amount=0.0, basis="clock", priced=False)
    t = LP.totals(parts)["B-1"]
    assert t["hours"] == pytest.approx(288.25)      # the hours are NOT dropped
    assert t["amount"] == pytest.approx(1700.0)     # and no rate is invented
    assert t["unpriced_hours"] == pytest.approx(188.25)

    s = LP.unpriced_summary(parts, names={"norate": "No Rate Person"})
    assert s["hours"] == pytest.approx(188.25)
    assert s["by_store"] == {"B-1": pytest.approx(188.25)}
    assert s["people"][0]["name"] == "No Rate Person"
    assert s["people"][0]["stores"] == ["B-1"]
    # NO DOLLAR IS DERIVED — the dollar is precisely what is not known.
    assert "amount" not in s and "dollars" not in s

    rows = {r["employee_id"]: r for r in LP.rows_for_store(parts, "B-1")}
    assert rows["norate"]["unpriced"] is True
    assert rows["norate"]["unpriced_hours"] == pytest.approx(188.25)
    assert rows["priced"]["unpriced"] is False


def test_a_fully_priced_ledger_says_nothing_is_missing():
    """A clean store must not carry a scary-looking empty warning."""
    parts = {}
    LP.add(parts, "B-1", "e1", hours=10.0, amount=200.0)
    s = LP.unpriced_summary(parts)
    assert s["hours"] == 0.0 and s["people"] == [] and s["by_store"] == {}


def test_several_spellings_of_one_store_fold_into_one_set_of_rows():
    """The P&L renders the figure under the canonical ADDRESS and the shifts carry the roster code;
    a physical store has several codes. One person must appear ONCE, with their whole contribution."""
    parts = {}
    LP.add(parts, "Chicago heights", "e1", hours=10.0, amount=200.0, basis="clock")
    LP.add(parts, "LUX-CHI-LINCOLN", "e1", hours=2.0, amount=40.0, basis="schedule")
    LP.add(parts, "Elsewhere", "e2", hours=99.0, amount=999.0)
    rows = LP.rows_for_stores(parts, ["Chicago heights", "LUX-CHI-LINCOLN"],
                              names={"e1": "A Person"})
    assert len(rows) == 1
    assert rows[0]["hours"] == pytest.approx(12.0)
    assert rows[0]["amount"] == pytest.approx(240.0)
    assert rows[0]["hours_by_basis"] == {"clock": pytest.approx(10.0),
                                         "schedule": pytest.approx(2.0)}
    assert LP.rows_for_stores(parts, []) == []
