"""§COMMCALC-128 — the ROUTE's capture answer, for every tenant, counts what was declared.

The unit tests pin the sentence; these pin the one caller that produces it, through the real
`router._calibration_answer`, on TWO tenants with different vocabularies — so neither tenant's
declaration can reach the other's answer and neither gets the other's sentence.

Measured defect: with `portal_reports` NULL the route answered `note` = "Nothing was saved, and no
new filter was found to add." and the browser printed "Reached 0 of 0 report pages and added 0
filters." in front of it. An operator who had declared nothing was told his portal gave nothing.
"""
import pytest

from app.modules.commcalc import router as r
from app.modules.commcalc import report_declaration as rd

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "854f6d7b-3b6b-4f4a-9f2f-6a6bd1d2f0aa"

# Each tenant's OWN words for its reports — never this file's, and never one standing in for the
# other (the 2026-10-30 rule).
HOUSE_ROWS = [{"key": "unified_return", "label": "Unified Return Report",
               "nav": ["Returns", "Unified Report"], "export": "csv", "params": []}]
OTHER_ROWS = [{"key": "devolucion_total", "label": "Devolucion Total",
               "nav": ["Devoluciones"], "export": "excel", "params": []}]


def _answer(org_id, editing, res):
    """The real route helper. `editing` is never None here, so no database is reached."""
    return r._calibration_answer(client=None, org_id=org_id, sid="sid-1", res=res, editing=editing)


@pytest.mark.parametrize("org_id", [HOUSE, OTHER])
def test_no_report_declared_is_not_reported_as_a_fruitless_read(org_id):
    a = _answer(org_id, [], {"reports": []})
    assert a["declared"] == 0 and a["pages"] == 0
    low = a["note"].lower()
    assert "no report" in low, a["note"]
    assert "no new filter was found" not in low, a["note"]


@pytest.mark.parametrize("org_id,rows", [(HOUSE, HOUSE_ROWS), (OTHER, OTHER_ROWS)])
def test_a_declared_report_that_was_read_keeps_the_counts(org_id, rows):
    captured = {"report": rows[0]["key"], "label": rows[0]["label"], "reached": True,
                "controls_seen": 4, "run_selector": "#run", "export_selector": "#csv",
                "params": [{"selector": "#from", "kind": "fill", "value": "{date_from}",
                            "label": "From"}]}
    a = _answer(org_id, [dict(x) for x in rows], {"reports": [captured]})
    assert a["declared"] == 1 and a["pages"] == 1 and a["reached"] == 1
    assert a["added"] == 1, a
    assert "1 of 1 report page" in a["note"] and "press Save" in a["note"], a["note"]


@pytest.mark.parametrize("org_id,rows", [(HOUSE, HOUSE_ROWS), (OTHER, OTHER_ROWS)])
def test_an_unsaved_declaration_still_counts_as_declared(org_id, rows):
    """A report just typed and not yet saved IS declared, so a capture that comes back with no page
    must not tell the operator he has declared nothing."""
    a = _answer(org_id, [dict(x) for x in rows], {"reports": []})
    assert a["declared"] == 1 and a["pages"] == 0
    assert "add a report" not in a["note"].lower(), a["note"]
    assert "1 report" in a["note"], a["note"]


@pytest.mark.parametrize("org_id", [HOUSE, OTHER])
def test_the_route_does_not_spell_the_sentence_itself(org_id):
    """The note is DEREFERENCED from the one home, never restated here — so a change to the
    sentence cannot leave the route behind."""
    a = _answer(org_id, [], {"reports": []})
    assert a["note"] == rd.capture_note(declared=0, pages=0, reached=0, added=0)


def test_one_tenants_declaration_never_reaches_the_others_answer():
    house = _answer(HOUSE, [dict(x) for x in HOUSE_ROWS], {"reports": []})
    other = _answer(OTHER, [dict(x) for x in OTHER_ROWS], {"reports": []})
    assert "Unified" not in other["note"] and "Devolucion" not in house["note"]
    # Neither tenant's report WORDS appear in a sentence at all: it counts, it does not quote.
    for a in (house, other):
        assert a["note"] == rd.capture_note(declared=1, pages=0, reached=0, added=0)
