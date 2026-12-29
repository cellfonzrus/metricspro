"""Unit: AN EXCEPTION REPORT IS INTERNAL TEXT (index §CORE-112, access probe run 364).

MEASURED ON PRODUCTION commit `ff8ce37`, 2026-12-29, signed in as the tenant admin:

    GET /api/v1/commcalc/payout-schedule/preview?period=' or 1=1--
      -> 500 {"detail":"payout preview failed: ValueError: invalid literal for int() with base 10: 'or'"}
    GET /api/v1/account/liabilities-due?date=' or 1=1--
      -> 500 {"detail":"liabilities-due failed: ValueError: Invalid isoformat string: \"' or 1=1--\""}

while fifteen sibling reads sent the same value answered the masked
`"A system error occurred. Reference: …"`. The two that leak CATCH their own exception and
interpolate it (`detail=f"… failed: {e}"`), so the answer is composed inside the handler and the
only boundary that reads a sentence is `core/setup_notice`.

★ THE CLASS: the boundary asks whether a sentence names a DATABASE fact, and a sentence naming a
PYTHON fact — the exception class and the interpreter's own message — is not that question. ★
`detail=f"save failed: {e}"` is the very shape §19.38 was written about; only the DB half of `{e}`
was enumerated, so `{'code': '23505', …}` is caught and `ValueError: …` walks out.

ONE HOME, EXTENDED, NOT A SIBLING: the same `SYSTEM_INTERNAL` detector and the same `SYSTEM_NOTICE`
sentence — one `{e}`, one question, one answer. By SHAPE (RULE TWO): a CamelCase identifier ending
`Error`/`Exception` followed by `:` or `(`, and the interpreter's traceback header. Never a bare
"error", which is a word a customer's own message may hold.

    python3 -m pytest tests/unit/test_an_exception_report_is_internal_text.py -q
"""
import json

import pytest

from app.core import setup_notice as sn

# The two production answers, verbatim (run 364), plus the sibling shapes the same `{e}` produces.
LEAKS = [
    "payout preview failed: ValueError: invalid literal for int() with base 10: 'or'",
    'liabilities-due failed: ValueError: Invalid isoformat string: "\' or 1=1--"',
    "could not read daily_closing: KeyError: 'store_code'",
    "Sales recon failed: TypeError: unsupported operand type(s) for +: 'int' and 'str'",
    "save failed: AttributeError: 'NoneType' object has no attribute 'data'",
    "RuntimeError: event loop is closed",
    "Traceback (most recent call last):\n  File \"/app/app/modules/x.py\", line 9, in go",
]


@pytest.mark.parametrize("text", LEAKS)
def test_an_exception_report_is_detected_as_internal(text):
    assert sn.is_system_internal(text), text


@pytest.mark.parametrize("text", LEAKS)
def test_an_exception_report_is_neutralized_to_the_one_sentence(text):
    out = sn.neutralize_text(text)
    assert sn.SYSTEM_NOTICE in out
    for needle in ("Error", "Exception", "Traceback", "invalid literal", "isoformat",
                   "daily_closing", "NoneType", "store_code"):
        assert needle not in out, needle


@pytest.mark.parametrize("text", LEAKS)
@pytest.mark.parametrize("key", ("detail", "note", "error", "hint", "message"))
def test_the_byte_prefilter_admits_it_so_the_body_is_read_at_all(text, key):
    """A detector the prefilter never reaches is not wired: `may_carry_hint` decides whether the
    body is parsed, and none of its markers matched an exception report."""
    assert sn.may_carry_hint(json.dumps({key: text}).encode()), key


def test_the_keyed_walk_rewrites_detail_and_logs_the_original():
    payload, originals = sn.neutralize({"detail": LEAKS[0]})
    assert payload["detail"] == sn.SYSTEM_NOTICE
    assert originals and LEAKS[0] in str(originals[0])


# ── ★ NO LOCKOUT ★ — a sentence that merely talks like one is untouched (the SAME object) ────────
PLAIN = [
    "Error: pick a store before running this.",
    "An error occurred while saving — check the entry.",
    "Terror Squad is not a valid vendor name.",
    "The exception you requested has been recorded.",
    "Mirror the September plan onto October?",
    "Value Error Logistics LLC has no store code.",
    "This period is not a month we can look up. Try 2026-11.",
]


@pytest.mark.parametrize("text", PLAIN)
def test_a_plain_message_that_only_talks_like_an_error_is_untouched(text):
    assert not sn.is_system_internal(text), text
    assert sn.neutralize_text(text) is text


def test_a_data_row_carrying_an_exception_report_is_never_touched():
    """The boundary never reads DATA. A report row whose cell holds such a string stays verbatim —
    `rows` is a LIST outside a message key, so the walk never enters it. (The byte prefilter may well
    admit the body: it only decides whether to PARSE, and the walk is what decides what is message.)"""
    rows = [{"note": LEAKS[0], "detail": LEAKS[1], "name": "ValueError Ltd"}]
    new, originals = sn.neutralize({"rows": rows, "count": 1})
    assert originals == [] and new["rows"] is rows


def test_a_setup_hint_still_wins_the_precedence():
    assert sn.neutralize_text('ValueError: relation "commcalc.x" does not exist') == sn.SETUP_NOTICE
