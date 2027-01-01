"""OWNER DIRECTIVE 2027-01-01: *"Move what is not required from opus to sonnet to save on the cost"*.

WRITTEN RED, BEFORE THE CODE. The defect these pin down is not "Opus is expensive" — it is that
**which model answers a purpose had no home**. One literal, `settings.ACCOUNT_ENGINE_MODEL`, was
read by nine unrelated call sites (a P&L write-up, six photo/document readers, a helpdesk reply, a
remediation triage), and two more call sites had quietly grown their OWN copies of the question
(`DATA_QA_MODEL`, `DOC_INTEL_MODEL`). Three copies of one fact is the duplicate defect the index
rules forbid; moving one of them to Sonnet by hand would have been the patchwork the owner banned.

So the fact gets ONE home — the call-site registry that already declares every purpose — and every
caller DEREFERENCES it. The cost saving is then a consequence of a declaration, not an edit.
"""
import pytest

from app.modules.billing import ai_model
from app.modules.billing import ai_usage


class _Settings:
    """A settings double. The resolver must read the tier pins off whatever it is given."""

    def __init__(self, **kw):
        self.AI_MODEL_JUDGMENT = "house-judgment-model"
        self.AI_MODEL_TRANSCRIPTION = "house-transcription-model"
        self.AI_MODEL_ROUTINE = "house-routine-model"
        for k, v in kw.items():
            setattr(self, k, v)


class TestEveryPurposeIsDeclared:
    def test_every_registered_call_site_declares_a_tier(self):
        missing = [s["purpose"] for s in ai_usage.AI_CALL_SITES if not s.get("tier")]
        assert missing == [], f"call sites with no declared tier: {missing}"

    def test_every_declared_tier_is_one_the_resolver_knows(self):
        unknown = sorted({s["tier"] for s in ai_usage.AI_CALL_SITES
                          if s["tier"] not in ai_model.TIERS})
        assert unknown == []

    def test_tier_for_reads_the_registry_and_not_a_second_list(self):
        for site in ai_usage.AI_CALL_SITES:
            assert ai_usage.tier_for(site["purpose"]) == site["tier"]

    def test_an_undeclared_purpose_has_no_tier(self):
        assert ai_usage.tier_for("a_purpose_nobody_declared") is None
        assert ai_usage.tier_for(None) is None
        assert ai_usage.tier_for("") is None


class TestTheRoutineWorkLeftOpus:
    """The owner's actual instruction, asserted purpose by purpose."""

    JUDGMENT = {"control_box_triage", "remediation_diagnose", "data_qa"}

    def test_the_narrative_that_is_98_percent_of_the_bill_is_routine(self):
        assert ai_usage.tier_for("account_narrative") == ai_model.ROUTINE

    def test_every_photo_and_document_reader_is_transcription_not_routine(self):
        """0.7% of the bill (measured). They keep the stronger model until somebody MEASURES the
        swap on real slips, labels and invoices — a misread bank amount costs more than a dollar."""
        for purpose in ("agency_ocr", "closing_deposit_slip_ocr", "closing_deposit_amount_ocr",
                        "pos_receipt_ocr", "dropoff_label_transcribe", "doc_intel_extraction"):
            assert ai_usage.tier_for(purpose) == ai_model.TRANSCRIPTION, purpose

    def test_the_transcription_pin_is_its_own_pin_even_though_it_points_where_judgment_does(self):
        """Two tiers, one model today. The separate pin is what makes the future move one line."""
        from app.core.config import settings
        assert ai_model.TIERS[ai_model.TRANSCRIPTION] != ai_model.TIERS[ai_model.JUDGMENT]
        assert settings.AI_MODEL_TRANSCRIPTION == settings.AI_MODEL_JUDGMENT

    def test_a_transcription_purpose_resolves_to_its_own_pin(self):
        s = _Settings(AI_MODEL_TRANSCRIPTION="reader-model")
        assert ai_model.resolve("dropoff_label_transcribe", settings=s) == "reader-model"
        assert ai_model.resolve("control_box_triage", settings=s) == "house-judgment-model"

    def test_only_the_judgment_purposes_stayed(self):
        stayed = {s["purpose"] for s in ai_usage.AI_CALL_SITES if s["tier"] == ai_model.JUDGMENT}
        assert stayed == self.JUDGMENT

    def test_the_house_routine_pin_is_a_sonnet_and_the_other_two_are_not(self):
        from app.core.config import settings
        assert "sonnet" in settings.AI_MODEL_ROUTINE
        assert "sonnet" not in settings.AI_MODEL_JUDGMENT
        assert "sonnet" not in settings.AI_MODEL_TRANSCRIPTION


class TestResolve:
    def test_a_routine_purpose_resolves_to_the_routine_pin(self):
        assert ai_model.resolve("account_narrative", settings=_Settings()) == "house-routine-model"

    def test_a_judgment_purpose_resolves_to_the_judgment_pin(self):
        assert ai_model.resolve("control_box_triage", settings=_Settings()) == "house-judgment-model"

    def test_a_per_purpose_pin_overrides_its_tier(self):
        s = _Settings(AI_MODEL_DATA_QA="a-specific-pin")
        assert ai_model.resolve("data_qa", settings=s) == "a-specific-pin"
        # and it does not leak to any other purpose on the same tier
        assert ai_model.resolve("control_box_triage", settings=s) == "house-judgment-model"

    def test_a_blank_per_purpose_pin_is_not_an_override(self):
        for blank in ("", "   ", None):
            s = _Settings(AI_MODEL_DATA_QA=blank)
            assert ai_model.resolve("data_qa", settings=s) == "house-judgment-model"

    def test_an_undeclared_purpose_is_refused_rather_than_guessed(self):
        with pytest.raises(ValueError):
            ai_model.resolve("a_purpose_nobody_declared", settings=_Settings())

    def test_a_missing_tier_pin_is_refused_rather_than_silently_empty(self):
        class _Blank:
            AI_MODEL_JUDGMENT = ""
            AI_MODEL_TRANSCRIPTION = ""
            AI_MODEL_ROUTINE = ""
        with pytest.raises(ValueError):
            ai_model.resolve("account_narrative", settings=_Blank())

    def test_resolve_answers_every_registered_purpose(self):
        s = _Settings()
        for site in ai_usage.AI_CALL_SITES:
            assert ai_model.resolve(site["purpose"], settings=s)

    def test_resolve_reads_the_real_settings_when_given_none(self):
        from app.core.config import settings
        assert ai_model.resolve("account_narrative") == settings.AI_MODEL_ROUTINE
