"""§COMMCALC-128 — a capture that had NOTHING TO READ must not report a fruitless read.

OWNER, 2026-12-15, of the trade-in portal: *"live login is not shwoing me anything"*.

MEASURED on production before writing a line. His live login worked: `core.access_log` holds
`POST …/live-login/start` 200 and eighteen `…/frame` 200s on 2026-12-10 23:07, and two
`…/live-login/calibrate` **200** at 23:10 — the page read he was told to run. The row's
`auth_message` is "Live session closed after inactivity (post-login).", so it signed in. And
`commcalc.data_source.portal_reports` on that login is **NULL**.

So the capture read ZERO pages, because zero were declared, and answered:

    "Reached 0 of 0 report pages and added 0 filters. Nothing was saved, and no new filter was
     found to add."

THE CLASS — ONE ABSENCE, TWO FACTS, for the fifth time in this module. `added == 0` means BOTH
"the pages were read and offered nothing new" AND "there were no pages to read at all", and the
sentence only ever spelled the first. A person who has declared no report is told his portal gave
nothing, when the truth is that nothing was asked of it. `pages: 0` was already in the payload and
no sentence read it.

AND A SECOND SPELLING OF THE SAME SENTENCE. The server composed a `note` and the browser composed
its own counts in front of it, so "what a capture found" had two homes. The browser now displays
the one sentence the server returns.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from app.modules.commcalc import report_declaration as rd          # noqa: E402


def test_no_report_declared_is_not_a_fruitless_read():
    note = rd.capture_note(declared=0, pages=0, reached=0, added=0)
    low = note.lower()
    assert "no report" in low or "declares no" in low, note
    # It must NOT be the sentence for "we read and found nothing".
    assert "no new filter was found" not in low, note
    assert "0 of 0" not in note, note


def test_no_report_declared_says_what_to_do_next():
    note = rd.capture_note(declared=0, pages=0, reached=0, added=0)
    assert "add a report" in note.lower(), note
    assert "nothing was saved" in note.lower(), note


def test_declared_but_unreachable_is_its_own_answer():
    note = rd.capture_note(declared=3, pages=3, reached=0, added=0)
    low = note.lower()
    assert "0 of 3" in note, note
    assert "no report" not in low and "add a report" not in low, note


def test_read_and_nothing_new_keeps_its_own_sentence():
    note = rd.capture_note(declared=2, pages=2, reached=2, added=0)
    assert "2 of 2" in note, note
    assert "no new filter was found" in note.lower(), note


def test_something_added_asks_for_a_save():
    note = rd.capture_note(declared=2, pages=2, reached=2, added=5)
    assert "5 filters" in note, note
    assert "save" in note.lower(), note
    assert "no new filter" not in note.lower(), note


def test_one_filter_and_one_page_read_as_singular():
    note = rd.capture_note(declared=1, pages=1, reached=1, added=1)
    assert "1 of 1 report page " in note, note
    assert "1 filter." in note, note
    assert "filters" not in note, note


def test_declared_rows_that_produced_no_page_is_not_a_zero_of_zero():
    """Reports ARE declared but the capture came back with no entry at all — a different fact
    again from "nothing is declared", and the one that means the capture itself failed."""
    note = rd.capture_note(declared=4, pages=0, reached=0, added=0)
    low = note.lower()
    assert "4" in note, note
    assert "add a report" not in low, note
    assert "0 of 0" not in note, note


def test_the_note_never_names_a_tenant_or_a_vendor():
    for args in ((0, 0, 0, 0), (3, 3, 0, 0), (2, 2, 2, 4)):
        note = rd.capture_note(declared=args[0], pages=args[1], reached=args[2], added=args[3])
        assert note == note.strip() and note.endswith(".") or note.endswith("!"), note
        for word in ("boost", "assurant", "vidapay", "ups"):
            assert word not in note.lower(), note


def test_counts_are_required_keywords():
    """Every count is a REQUIRED keyword: a default would let a caller that never counted the
    declaration answer the question (the 2026-10-30 rule, in its smallest form)."""
    import inspect
    sig = inspect.signature(rd.capture_note)
    for name in ("declared", "pages", "reached", "added"):
        p = sig.parameters[name]
        assert p.kind is inspect.Parameter.KEYWORD_ONLY, name
        assert p.default is inspect.Parameter.empty, name
