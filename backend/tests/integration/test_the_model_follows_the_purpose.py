"""Integration: the model a call site actually uses comes from the purpose it declares.

OWNER DIRECTIVE 2027-01-01 — *"Move what is not required from opus to sonnet to save on the cost"*.

The unit tests prove the DECISION (`ai_model.resolve`). These prove the WIRING: that the id which
reaches the provider on a real compute is the one the registry declares, that a tenant cannot be
served another tenant's model choice, and — the check that matters most here — that moving a purpose
between tiers moves the real call without any code changing, which is the whole reason the fact was
given a home instead of being edited in nine places.

MULTI-TENANT (owner rule 2026-10-30): a model id is a house POLICY, not a tenant's vocabulary, so
the assertion is the opposite of the usual one — every tenant must get the SAME declared model for a
purpose, and no per-tenant model path may exist at all. A per-tenant model would be the per-tenant
code RULE TWO forbids, wearing a config hat.
"""
import pytest

from app.modules.account import statement_engine
from app.modules.billing import ai_model, ai_usage

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
PERIOD = "October 2026"

pytestmark = pytest.mark.integration


class _Usage:
    input_tokens, output_tokens = 1000, 100


class _Block:
    type, text = "text", "Revenue was $100 and the books balance."


class _Msg:
    usage, content = _Usage(), [_Block()]


class _Recorder:
    def __init__(self):
        self.calls = []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        return _Msg()


@pytest.fixture
def provider(monkeypatch):
    """A counting double in place of the provider, recording the model each call asks for."""
    import anthropic
    from app.core.config import settings
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-key", raising=False)
    rec = _Recorder()
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: rec)
    return rec


def _seed(db, org):
    db.seed("storeops.tenants", [{"org_id": org, "name": "T", "is_active": True}])
    db.seed("commcalc.store_expenses", [
        {"org_id": org, "period": PERIOD, "store": "S1", "expense_name": "Rent / Lease",
         "expense_type": "Fixed", "amount": 100.0, "source_key": None,
         "created_at": "2026-10-01T00:00:00+00:00"}])


class TestTheRealCallUsesTheDeclaredModel:
    def test_a_real_compute_asks_the_provider_for_the_routine_model(self, fake_supabase, provider):
        from app.core.config import settings
        _seed(fake_supabase, HOUSE)
        statement_engine.compute_and_store(fake_supabase, HOUSE, PERIOD)
        assert len(provider.calls) == 1
        assert provider.calls[0]["model"] == settings.AI_MODEL_ROUTINE
        assert "sonnet" in provider.calls[0]["model"], (
            "the write-up that was 98% of the AI bill is the purpose the owner asked to move")

    def test_the_stored_snapshot_records_the_model_that_actually_answered(self, fake_supabase,
                                                                         provider):
        from app.core.config import settings
        _seed(fake_supabase, HOUSE)
        statement_engine.compute_and_store(fake_supabase, HOUSE, PERIOD)
        rows = [r for r in fake_supabase.rows("commcalc.account_statements")
                if r.get("scope_key") == "consolidated" and r.get("statement_type") == "pl"]
        assert rows and rows[0]["model"] == settings.AI_MODEL_ROUTINE

    def test_moving_the_tier_moves_the_real_call_with_no_code_change(self, fake_supabase, provider,
                                                                    monkeypatch):
        """THE WHOLE POINT. One pin, and the call that reaches the provider follows it."""
        from app.core.config import settings
        monkeypatch.setattr(settings, "AI_MODEL_ROUTINE", "a-different-model", raising=False)
        _seed(fake_supabase, HOUSE)
        statement_engine.compute_and_store(fake_supabase, HOUSE, PERIOD)
        assert provider.calls[0]["model"] == "a-different-model"

    def test_a_per_purpose_pin_moves_only_that_purpose(self, monkeypatch):
        """A per-purpose pin must be a DECLARED settings field: this settings model forbids extra
        ones, so an undeclared `AI_MODEL_<PURPOSE>` would be an override that overrides nothing."""
        from app.core.config import settings
        monkeypatch.setattr(settings, "AI_MODEL_DATA_QA", "just-this-one", raising=False)
        assert ai_model.resolve("data_qa") == "just-this-one"
        assert ai_model.resolve("control_box_triage") == settings.AI_MODEL_JUDGMENT

    def test_an_undeclared_per_purpose_pin_cannot_be_set_at_all(self):
        """Proved, rather than assumed: the field simply does not exist, so nobody can believe in
        an override that silently does nothing."""
        from app.core.config import settings
        assert not hasattr(settings, "AI_MODEL_ACCOUNT_NARRATIVE")
        with pytest.raises(ValueError):
            settings.AI_MODEL_ACCOUNT_NARRATIVE = "x"


class TestEveryTenantGetsTheSameDeclaredModel:
    """A model id is a POLICY. The cross-tenant property here is SAMENESS, not separation."""

    def test_both_tenants_narrate_on_the_same_declared_model(self, fake_supabase, provider):
        from app.core.config import settings
        for org in (HOUSE, OTHER):
            _seed(fake_supabase, org)
            statement_engine.compute_and_store(fake_supabase, org, PERIOD)
        assert len(provider.calls) == 2
        assert {c["model"] for c in provider.calls} == {settings.AI_MODEL_ROUTINE}

    def test_resolve_cannot_be_asked_about_a_tenant_at_all(self):
        """No org argument means no per-tenant model path can exist to leak through."""
        names = ai_model.resolve.__code__.co_varnames[:ai_model.resolve.__code__.co_argcount
                                                      + ai_model.resolve.__code__.co_kwonlyargcount]
        assert "org" not in " ".join(names)
        assert set(names) == {"purpose", "settings"}

    def test_every_registered_purpose_resolves_for_every_tenant_identically(self):
        first = {s["purpose"]: ai_model.resolve(s["purpose"]) for s in ai_usage.AI_CALL_SITES}
        second = {s["purpose"]: ai_model.resolve(s["purpose"]) for s in ai_usage.AI_CALL_SITES}
        assert first == second and all(first.values())


class TestTheReadersWereNotMovedUnmeasured:
    def test_the_photo_and_document_readers_still_resolve_to_the_stronger_model(self):
        from app.core.config import settings
        for purpose in ("agency_ocr", "closing_deposit_slip_ocr", "closing_deposit_amount_ocr",
                        "pos_receipt_ocr", "dropoff_label_transcribe", "doc_intel_extraction"):
            assert ai_model.resolve(purpose) == settings.AI_MODEL_TRANSCRIPTION, purpose
            assert "sonnet" not in ai_model.resolve(purpose), purpose

    def test_the_deposit_slip_reader_still_takes_its_tenant_row_over_the_house_default(self):
        """RULE TWO: the per-org row is config and keeps winning; only its FALLBACK was a literal."""
        import app.modules.closing.router as closing
        assert closing._DEFAULT_OCR_MODEL is None, (
            "the house default is dereferenced per call, never stored as a literal here")
