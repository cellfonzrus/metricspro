"""Integration: the statement compute does not re-buy a write-up of figures that have not moved.

OWNER DIRECTIVE 2027-01-01 — *"need to see where are the 70 summaries and other usages are coming
from so we can limit them"*. They came from here. `account_narrative` was 1,190 calls and 98% of the
platform's whole AI bill in December, and the hourly shape proved it was waste rather than volume:
the same three write-ups re-bought every hour, at repeating input token counts, for one tenant,
while the figures stood still. The `account-run-due` sweep fires every 15 minutes; each rebuild of a
stale period bought a fresh paragraph about numbers that were byte-identical to the narrated ones.

The unit tests prove the DECISION (`ai_cache.reusable_answer`). These prove the WIRING over the real
`statement_engine.compute_and_store` and the real `engine._narrate`, against the house database
double: that a second compute of unchanged figures makes NO outbound call, that a changed figure
buys immediately, that a failed call is recorded rather than vanishing, and — the owner's
2026-10-30 rule — that one tenant's paragraph can never be served to another tenant.
"""
import pytest

from app.modules.account import engine, statement_engine

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
PERIOD = "October 2026"

pytestmark = pytest.mark.integration


class _Usage:
    input_tokens, output_tokens = 4321, 210


class _Block:
    type, text = "text", "Revenue was $100 and the books balance."


class _Msg:
    usage, content = _Usage(), [_Block()]


class _Recorder:
    """Stands in for the Anthropic client. Counts the calls, which is the whole point."""

    def __init__(self, raises=None):
        self.calls, self._raises = [], raises
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        if self._raises:
            raise self._raises
        return _Msg()


@pytest.fixture
def narrating(monkeypatch):
    """Turn the narrative on and put a counting double in front of the provider.

    `engine._narrate` imports `Anthropic` inside the function body, so the patch has to land on the
    `anthropic` module itself — patching an attribute of `engine` would bind nothing.
    """
    import anthropic
    from app.core.config import settings
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-key", raising=False)
    # index §CORE-122: the narrative no longer reads a model setting of its own. It declares
    # itself ROUTINE and `billing/ai_model.resolve` hands it the house routine pin, so THAT is
    # what this fixture pins — patching the retired setting would pin nothing and the model
    # assertions below would pass or fail on whatever the deployment happens to hold.
    monkeypatch.setattr(settings, "AI_MODEL_ROUTINE", "claude-sonnet-5-6", raising=False)
    made = {}

    def _factory(raises=None):
        rec = _Recorder(raises)
        made["rec"] = rec
        monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: rec)
        return rec

    return _factory


def _seed_one_month(db, org=HOUSE, amount=100.0):
    """The smallest shape that makes `compute_and_store` produce a consolidated P&L."""
    db.seed("storeops.tenants", [{"org_id": org, "name": "T", "is_active": True}])
    db.seed("commcalc.store_expenses", [
        {"org_id": org, "period": PERIOD, "store": "S1", "expense_name": "Rent / Lease",
         "expense_type": "Fixed", "amount": amount, "source_key": None,
         "created_at": "2026-10-01T00:00:00+00:00"}])


def _narratives(db, org=HOUSE):
    return [r for r in db.rows("commcalc.account_statements")
            if r.get("org_id") == org and r.get("statement_type") == "pl"
            and r.get("scope_key") == "consolidated"]


class TestTheSameFiguresAreNarratedOnce:
    def test_a_second_compute_of_unchanged_figures_makes_no_call(self, fake_supabase, narrating):
        rec = narrating()
        _seed_one_month(fake_supabase)

        statement_engine.compute_and_store(fake_supabase, HOUSE, PERIOD)
        assert len(rec.calls) == 1, "the first compute must buy the narrative"
        first = _narratives(fake_supabase)[0]["narrative"]

        statement_engine.compute_and_store(fake_supabase, HOUSE, PERIOD)
        assert len(rec.calls) == 1, (
            "the figures did not move, so the second compute must reuse the paragraph already "
            "paid for — this is the 70-a-day defect")
        assert _narratives(fake_supabase)[0]["narrative"] == first
        assert _narratives(fake_supabase)[0]["model"] == "claude-sonnet-5-6", \
            "a reused answer keeps the model that actually wrote it, not 'deterministic'"

    def test_the_twenty_fourth_compute_of_the_day_still_makes_no_call(self, fake_supabase,
                                                                     narrating):
        """The measured pattern was 24 hourly rebuilds; one call is the whole day's bill."""
        rec = narrating()
        _seed_one_month(fake_supabase)
        for _ in range(24):
            statement_engine.compute_and_store(fake_supabase, HOUSE, PERIOD)
        assert len(rec.calls) == 1

    def test_a_changed_figure_buys_a_fresh_narrative_at_once(self, fake_supabase, narrating):
        """No TTL and no throttle: the key IS the figures, so nothing is ever served stale."""
        rec = narrating()
        _seed_one_month(fake_supabase, amount=100.0)
        statement_engine.compute_and_store(fake_supabase, HOUSE, PERIOD)

        fake_supabase.seed("commcalc.store_expenses", [
            {"org_id": HOUSE, "period": PERIOD, "store": "S1", "expense_name": "Utilities",
             "expense_type": "Fixed", "amount": 999.0, "source_key": None,
             "created_at": "2026-10-02T00:00:00+00:00"}])
        statement_engine.compute_and_store(fake_supabase, HOUSE, PERIOD)
        assert len(rec.calls) == 2, "a moved figure must be narrated immediately"

    def test_the_digest_is_stored_with_the_figures_and_is_not_a_figure(self, fake_supabase,
                                                                      narrating):
        narrating()
        _seed_one_month(fake_supabase)
        statement_engine.compute_and_store(fake_supabase, HOUSE, PERIOD)
        payload = _narratives(fake_supabase)[0]["payload"]
        assert len(payload[engine.NARRATIVE_DIGEST_KEY]) == 64
        # DISPLAY-ONLY: it must never reach a figure the statement adds up.
        assert engine.NARRATIVE_DIGEST_KEY not in {l.get("key") for s in payload.get("sections", [])
                                                  for l in s.get("lines", [])}

    def test_the_old_engine_path_reuses_too(self, fake_supabase, narrating):
        """`engine.compute_and_store` is the superseded path but is still importable and still
        narrates, so it gets the same fix — a sibling left unfixed is the same defect in a hat."""
        rec = narrating()
        _seed_one_month(fake_supabase)
        engine.compute_and_store(fake_supabase, HOUSE, PERIOD)
        engine.compute_and_store(fake_supabase, HOUSE, PERIOD)
        assert len(rec.calls) == 1


class TestAFailedCallIsRecordedAndNeverFrozen:
    def test_a_refused_call_is_recorded_as_spend_with_its_error(self, fake_supabase, narrating,
                                                                monkeypatch):
        """The December hole: the spend cap refused us for four days and `core.ai_call_audit` held
        nothing at all, because `record()` was reached only on the success path."""
        from app.modules.billing import ai_meter
        rows = []
        monkeypatch.setattr(ai_meter, "record",
                            lambda *a, **k: rows.append((a, k)) or True)
        narrating(raises=RuntimeError("You have reached your specified API usage limits"))
        _seed_one_month(fake_supabase)
        statement_engine.compute_and_store(fake_supabase, HOUSE, PERIOD)

        assert rows, "a failed attempt is real behaviour and must reach the meter"
        assert rows[0][0][0] == "account_narrative"
        assert "RuntimeError" in (rows[0][1].get("error") or "")

    def test_a_refusal_is_not_carried_forward_when_the_cap_lifts(self, fake_supabase, narrating):
        """`(Narrative unavailable: ...)` must never become the cached answer, or one bad minute
        would outlive the outage for as long as the figures held still."""
        rec = narrating(raises=RuntimeError("capped"))
        _seed_one_month(fake_supabase)
        statement_engine.compute_and_store(fake_supabase, HOUSE, PERIOD)
        assert "Narrative unavailable" in _narratives(fake_supabase)[0]["narrative"]

        rec._raises = None                                   # the cap resets
        statement_engine.compute_and_store(fake_supabase, HOUSE, PERIOD)
        assert "Narrative unavailable" not in _narratives(fake_supabase)[0]["narrative"]


class TestEveryTenantAndNoLeakBetweenThem:
    def test_each_tenant_gets_its_own_narrative_and_its_own_saving(self, fake_supabase, narrating):
        rec = narrating()
        _seed_one_month(fake_supabase, org=HOUSE, amount=100.0)
        _seed_one_month(fake_supabase, org=OTHER, amount=100.0)

        for org in (HOUSE, OTHER):
            statement_engine.compute_and_store(fake_supabase, org, PERIOD)
        assert len(rec.calls) == 2, "two tenants, two narratives — neither serves the other"

        for org in (HOUSE, OTHER):
            statement_engine.compute_and_store(fake_supabase, org, PERIOD)
        assert len(rec.calls) == 2, "and each tenant reuses its OWN answer on the second pass"

        assert _narratives(fake_supabase, HOUSE), "house kept its paragraph"
        assert _narratives(fake_supabase, OTHER), "the other tenant kept its own"

    def test_one_tenants_stored_answer_cannot_be_read_by_another(self, fake_supabase, narrating):
        """The read is the guarantee: `previous_narrative` is org-scoped, and `ai_cache` knows
        nothing about tenants, so the row it compares must already be the caller's own."""
        narrating()
        _seed_one_month(fake_supabase, org=HOUSE)
        statement_engine.compute_and_store(fake_supabase, HOUSE, PERIOD)
        assert engine.previous_narrative(fake_supabase, HOUSE, PERIOD)["answer"]
        assert engine.previous_narrative(fake_supabase, OTHER, PERIOD) is None
