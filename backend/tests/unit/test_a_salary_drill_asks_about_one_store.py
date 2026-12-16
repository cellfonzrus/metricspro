"""§STOREOPS-21.7 — A SALARY FIGURE'S DRILL-DOWN IS ABOUT THE FIGURE THAT WAS CLICKED.

OWNER REPORT 2026-12-16, verbatim: *"the salary break is giving the break up aof all salries , only
the break up is required for the store it was clicked for"*.

THE CLASS. §STOREOPS-21 taught two builders WHICH lines drill (`coa.PEOPLE_DRILL_LINES`) and
nothing at all about WHAT a given line's figure is a figure OF. A P&L narrowed to one store, or read
under a `store:` / `company:` scope, therefore rendered that store's own wages and asked the
drill-down about the estate — so the reader was handed everyone's pay for an answer to a question
about one store. The subject is not guessable from a line key, exactly as the affordance was not:
the builder that NARROWED the figure is the only thing that knows, and it now says so on the line.
"""
from app.modules.account import engine, statement_filter


SPEC = [("wages", "Wages / hourly payroll", "opex", "auto", "store"),
        ("rent", "Rent", "opex", "auto", "store")]
SECTIONS = [("Operating expenses", "opex")]


def _inputs(by_store):
    # The shape `coa` hands the engine: the per-store roll-up AND the org-wide `detail` the
    # consolidated scope reads instead of re-summing.
    return {"wages": {"by_store": dict(by_store), "detail": dict(by_store), "company_wide": 0.0},
            "rent": {"by_store": {"A": 100.0}, "detail": {"A": 100.0}, "company_wide": 0.0}}


def _line(st, key="wages"):
    for sec in st["sections"]:
        for ln in sec["lines"]:
            if ln.get("key") == key:
                return ln
    raise AssertionError(f"no {key} line")


def test_a_store_scoped_statement_names_the_store_its_wages_figure_is_of():
    st = engine._assemble(_inputs({"A": 300.0, "B": 700.0}), [], SPEC, {}, SECTIONS,
                          "store:A", {"A"}, False)
    ln = _line(st)
    assert ln["amount"] == 300.0
    assert ln["people_drill"] is True
    assert ln["drill_stores"] == ["A"], "the figure is store A's, so its drill-down is store A's"


def test_a_company_scoped_statement_names_that_company_s_stores():
    st = engine._assemble(_inputs({"A": 300.0, "B": 700.0, "C": 11.0}), [], SPEC, {}, SECTIONS,
                          "company:x", {"A", "C"}, False)
    assert _line(st)["drill_stores"] == ["A", "C"]


def test_the_consolidated_statement_names_no_store_because_it_is_every_store():
    st = engine._assemble(_inputs({"A": 300.0, "B": 700.0}), [], SPEC, {}, SECTIONS,
                          "consolidated", None, True)
    ln = _line(st)
    assert ln["people_drill"] is True
    assert "drill_stores" not in ln, "no narrowing is not an empty narrowing"


def test_a_line_that_does_not_drill_to_people_never_carries_a_subject():
    st = engine._assemble(_inputs({"A": 300.0}), [], SPEC, {}, SECTIONS, "store:A", {"A"}, False)
    rent = _line(st, "rent")
    assert "people_drill" not in rent and "drill_stores" not in rent


def test_the_filtered_statement_names_the_stores_the_filter_bound():
    payloads = [{"sections": [{"name": "Operating expenses", "type": "opex",
                               "lines": [{"key": "wages", "label": "Wages", "kind": "auto",
                                          "amount": 120.0}]}]}]
    agg = statement_filter.aggregate(payloads, "pl", drill_stores=["b st", "a st"])
    ln = _line(agg)
    assert ln["people_drill"] is True
    assert ln["drill_stores"] == ["a st", "b st"], "sorted, so one figure has one spelling of its subject"


def test_a_filtered_statement_given_no_stores_names_none_rather_than_an_empty_list():
    payloads = [{"sections": [{"name": "Operating expenses", "type": "opex",
                               "lines": [{"key": "wages", "label": "Wages", "kind": "auto",
                                          "amount": 120.0}]}]}]
    ln = _line(statement_filter.aggregate(payloads, "pl"))
    assert "drill_stores" not in ln
