"""Unit: WHOSE REFUSAL WAS THIS (index §CORE-110, access-probe run 362, 2026-12-27).

The pure condition. A control in FRONT of the data API can refuse the request the app forwards; the
platform used to catch that and report it as its own crash — a masked 500 plus a `system_error` row
carrying a traceback for something that never failed.

The two directions that matter equally:
  • an edge refusal IS recognised (or a legitimate value that trips the rule stays unexplainable);
  • the data API ANSWERING about data is NOT (or a real bug would be filed as somebody else's
    refusal and never fixed — the mirror defect).

    python3 -m pytest tests/unit/test_upstream_refusal_is_not_our_crash.py -q
"""
from app.core import upstream_refusal as ur


class _APIError(Exception):
    """The shape postgrest raises: attributes AND the single dict argument."""
    def __init__(self, d):
        super().__init__(d)
        self.code = d.get("code")
        self.message = d.get("message")
        self.details = d.get("details")
        self.hint = d.get("hint")


class _DictOnly(Exception):
    """Same payload, carried ONLY as the argument — a client version that sets no attributes."""


# ── the measured instance ────────────────────────────────────────────────────────────────────────
def test_the_measured_403_markup_page_is_somebody_elses_refusal():
    """Verbatim shape of what production answered for `?status=' or 1=1--` on 2026-12-27."""
    v = ur.classify(_APIError({"message": "Forbidden", "code": "403", "hint": None,
                               "details": "<!DOCTYPE html>\n<html class=\"no-js\" lang=\"en-US\">"}))
    assert v is not None
    assert v["status"] == 400
    assert v["category"] == ur.REFUSED
    assert v["severity"] == "warning"
    assert v["upstream_status"] == 403


def test_the_same_payload_carried_only_as_the_argument_is_recognised_too():
    v = ur.classify(_DictOnly({"message": "Forbidden", "code": "403",
                               "details": "<html><head><title>Access denied</title>"}))
    assert v is not None and v["status"] == 400


def test_the_sentence_names_no_product_host_column_or_status():
    v = ur.classify(_APIError({"message": "Forbidden", "code": "403", "details": "<!DOCTYPE html>"}))
    low = v["detail"].lower()
    for needle in ("sql", "postgrest", "supabase", "cloudflare", "403", "forbidden", "firewall",
                   "table", "column", "org_id", "railway"):
        assert needle not in low, needle
    assert v["detail"].strip().endswith(".")


# ── ★ the mirror direction: the data API answering about data is OURS ★ ───────────────────────────
def test_a_sqlstate_error_is_ours_and_stays_a_crash():
    """`column customers.phone does not exist` is the real w9-status bug — a 500 is the honest answer
    until somebody fixes the column name. Misreading it as an edge refusal would bury it."""
    assert ur.classify(_APIError({"message": "column customers.phone does not exist",
                                  "code": "42703", "details": None, "hint": None})) is None


def test_a_pgrst_code_is_ours():
    assert ur.classify(_APIError({"message": "JSON object requested, multiple rows returned",
                                  "code": "PGRST116", "details": None, "hint": None})) is None


def test_a_unique_violation_is_ours():
    assert ur.classify(_APIError({"message": "duplicate key value violates unique constraint",
                                  "code": "23505", "details": "Key (org_id, code)=(…) exists."})) is None


def test_a_plain_exception_is_ours():
    assert ur.classify(ValueError("boom")) is None
    assert ur.classify(KeyError("k")) is None
    assert ur.classify(Exception()) is None


def test_no_input_at_all_never_raises():
    assert ur.classify(None) is None


def test_a_numeric_code_WITHOUT_an_edge_shaped_payload_is_ours():
    """★ THE SECOND REQUIRED FACT ★ If the data API itself ever starts reporting numeric codes, its
    real errors must not be swallowed as somebody else's refusal."""
    assert ur.classify(_APIError({"message": "null value in column \"org_id\" violates not-null",
                                  "code": "400", "details": "Failing row contains (…)"})) is None


# ── the status a caller is given is chosen by MEANING, not by a code list ────────────────────────
def test_rate_limiting_is_answered_as_rate_limiting():
    v = ur.classify(_APIError({"message": "Too Many Requests", "code": "429", "details": "<html>"}))
    assert v["status"] == 429 and v["category"] == ur.RATE_LIMITED and v["severity"] == "warning"


def test_an_unreachable_store_is_answered_as_unavailable_and_logged_as_an_error():
    for code in ("502", "503", "504", "522"):
        v = ur.classify(_APIError({"message": "Service Unavailable", "code": code,
                                   "details": "<!DOCTYPE html>"}))
        assert v["status"] == 503, code
        assert v["category"] == ur.UNREACHABLE and v["severity"] == "error", code


def test_a_bare_reason_phrase_with_no_markup_is_still_the_hop_in_front():
    v = ur.classify(_APIError({"message": "Forbidden", "code": "403", "details": None, "hint": None}))
    assert v is not None and v["upstream_status"] == 403


def test_a_three_digit_code_outside_the_http_range_is_not_a_status():
    assert ur.classify(_APIError({"message": "Forbidden", "code": "100", "details": "<html>"})) is None
    assert ur.classify(_APIError({"message": "Forbidden", "code": "42", "details": "<html>"})) is None


def test_every_category_has_a_sentence_a_status_and_a_severity():
    for cat in (ur.REFUSED, ur.RATE_LIMITED, ur.UNREACHABLE):
        assert ur.SENTENCES[cat].strip()
        assert ur.SEVERITIES[cat] in ("warning", "error")
        assert 400 <= ur._STATUS_FOR[cat] <= 599
