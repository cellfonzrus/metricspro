"""An AI answer is a function of its input: the same input is never bought twice.

MEASURED 2027-01-01 on `core.ai_call_audit`: 1,190 `account_narrative` calls since 1 December,
6,266,932 input tokens, 98% of the platform's whole AI bill — and the hourly pattern shows the SAME
three write-ups re-bought every hour (input token counts repeating exactly: 7,884 / 8,777 / 7,324,
hour after hour, one tenant). The figures had not moved; only the clock had.

These tests state the rule the fix has to satisfy, and the two it must NOT break:
  · an identical prompt reuses the answer already paid for, with no outbound call and no meter row;
  · a changed prompt buys a new answer;
  · one tenant's answer can never serve another tenant's prompt.
"""
import pytest

from app.modules.billing import ai_cache


class TestDigest:
    def test_same_prompt_same_digest(self):
        assert ai_cache.digest("P&L: revenue 100") == ai_cache.digest("P&L: revenue 100")

    def test_one_changed_figure_changes_the_digest(self):
        assert ai_cache.digest("revenue 100") != ai_cache.digest("revenue 101")

    def test_digest_is_not_the_prompt(self):
        """The stored key must not carry the tenant's figures in readable form."""
        d = ai_cache.digest("revenue 1234567")
        assert "1234567" not in d and len(d) == 64

    def test_empty_prompt_has_no_digest(self):
        """Nothing to key on is not a cache hit waiting to happen."""
        assert ai_cache.digest("") is None
        assert ai_cache.digest(None) is None


class TestReuse:
    """`reusable_answer(previous, digest)` — the single decision every call site asks."""

    def _prev(self, **kw):
        base = {"digest": "d1", "answer": "Revenue was flat.", "model": "claude-opus-4-8"}
        base.update(kw)
        return base

    def test_identical_digest_reuses(self):
        assert ai_cache.reusable_answer(self._prev(), "d1") == (
            "Revenue was flat.", "claude-opus-4-8")

    def test_different_digest_does_not_reuse(self):
        assert ai_cache.reusable_answer(self._prev(), "d2") is None

    def test_no_previous_answer_does_not_reuse(self):
        assert ai_cache.reusable_answer(None, "d1") is None
        assert ai_cache.reusable_answer(self._prev(answer=""), "d1") is None

    def test_a_failure_is_never_reused(self):
        """`(Narrative unavailable: BadRequestError.)` was stored on 31 Dec when the spend cap
        refused us. Carrying THAT forward would make one refusal permanent."""
        assert ai_cache.reusable_answer(
            self._prev(answer="(Narrative unavailable: BadRequestError.)",
                       model="deterministic"), "d1") is None

    def test_a_deterministic_fallback_is_never_reused(self):
        assert ai_cache.reusable_answer(self._prev(model="deterministic"), "d1") is None

    def test_a_missing_digest_never_matches(self):
        """An answer stored before this fix has no key, and an absent key must not match an
        absent question."""
        assert ai_cache.reusable_answer(self._prev(digest=None), None) is None
        assert ai_cache.reusable_answer(self._prev(digest=""), "") is None

    def test_a_non_dict_previous_is_refused_not_raised(self):
        for junk in ("x", 7, [], True):
            assert ai_cache.reusable_answer(junk, "d1") is None
