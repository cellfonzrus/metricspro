"""§CORE-71 — a refusal that depends on a store lookup cannot be GIVEN when the identifier cannot be
stored, so the identifier's SHAPE is refused before the store is ever asked.

Measured on production 2026-12-06 by the access probe's blast-radius sweep (index §CORE-42): of the
186 id-keyed GET operations the platform serves, 172 answered a confined employee 403 and SIX
answered a masked 500 — `GET /api/v1/chat/channels/zzz/messages`, `.../members`,
`.../attachments/sign`, `GET /api/v1/helpdesk/tickets/zzz`,
`.../tickets/zzz/attachments/zzz/url` and `GET /api/v1/hr/onboarding/me/task/zzz/document/zzz`.
A uuid-shaped value (dashed OR bare hex, any case) answered 403 "you are not a member of this
conversation"; anything that is not a uuid answered `{"detail":"A system error occurred. Reference:
…"}`. The discriminator is Postgres' own type cast: PostgREST rejects the filter, the client raises,
and HardeningMiddleware masks it.

It fails CLOSED — no row is returned — so this is not a leak. It is a GATE THAT DID NOT ANSWER, and
a gate whose refusal depends on the store being reachable is a different gate from the one the
harnesses prove.
"""
import pytest

from app.core import stored_id


class TestTheOneHome:
    def test_a_dashed_uuid_can_name_a_stored_row(self):
        assert stored_id.can_name_a_stored_row("55c5df6e-0f26-4cca-967b-485bd629c678") is True

    def test_bare_hex_can_too_because_postgres_casts_it(self):
        assert stored_id.can_name_a_stored_row("55c5df6e0f264cca967b485bd629c678") is True

    def test_case_is_not_the_question(self):
        assert stored_id.can_name_a_stored_row("55C5DF6E-0F26-4CCA-967B-485BD629C678") is True

    @pytest.mark.parametrize("value", [
        "zzz-not-an-id", "123", "general", "", "   ", "{channel_id}", "' or 1=1--",
        "55c5df6e-0f26-4cca-967b-485bd629c67", "55c5df6e-0f26-4cca-967b-485bd629c6789",
        None, 7, [],
    ])
    def test_everything_postgres_would_refuse_is_refused_here(self, value):
        assert stored_id.can_name_a_stored_row(value) is False

    def test_the_predicate_never_raises_on_any_input(self):
        class Hostile:
            def __str__(self):
                raise RuntimeError("no")
        assert stored_id.can_name_a_stored_row(Hostile()) is False


class TestTheCallersDereferenceIt:
    """The rule has ONE home. A caller asks it; nobody re-implements the cast."""

    def test_chat_asks_the_one_home(self):
        from app.modules.chat import router as chat
        assert chat.stored_id is stored_id

    def test_helpdesk_asks_the_one_home(self):
        from app.modules.helpdesk import router as hd
        assert hd.stored_id is stored_id

    def test_hr_asks_the_one_home(self):
        from app.modules.hr import router as hr
        assert hr.stored_id is stored_id


class TestChatRefusesWithoutAskingTheStore:
    """The production shape: the store RAISES on a non-uuid. The gate must refuse anyway."""

    def _exploding_store(self):
        def boom(*a, **k):
            raise AssertionError("the gate asked the store about an id the store cannot hold")
        return boom

    def test_require_channel_member_refuses_a_non_uuid_without_a_lookup(self, monkeypatch):
        from fastapi import HTTPException

        from app.modules.chat import router as chat
        monkeypatch.setattr(chat, "sb", self._exploding_store())
        with pytest.raises(HTTPException) as e:
            chat._require_channel_member("org", "zzz-not-an-id", "E297")
        assert e.value.status_code == 403

    def test_the_refusal_is_the_same_one_an_unknown_channel_gets(self, monkeypatch):
        """No existence oracle: 'malformed' and 'not yours' must be indistinguishable."""
        from fastapi import HTTPException

        from app.modules.chat import router as chat
        monkeypatch.setattr(chat, "_is_member", lambda *a, **k: False)
        with pytest.raises(HTTPException) as unknown:
            chat._require_channel_member("org", "55c5df6e-0f26-4cca-967b-485bd629c678", "E297")
        monkeypatch.setattr(chat, "sb", self._exploding_store())
        with pytest.raises(HTTPException) as malformed:
            chat._require_channel_member("org", "zzz-not-an-id", "E297")
        assert malformed.value.status_code == unknown.value.status_code
        assert str(malformed.value.detail) == str(unknown.value.detail)


# ── recovery (index §CORE-102, access-probe run 353, 2026-12-18) ─────────────────────────────────
# Measured on production as the tenant ADMIN — the caller the rep gate does not refuse, and the only
# caller that can see this class, because every /recovery route answers a confined employee 403 at
# the door. `GET /api/v1/recovery/claims/123` and `.../123/document` answered a masked 500, while a
# well-formed uuid naming no row answered 404 "not found": the store's own cast was the gate.
class TestRecoveryRefusesWithoutAskingTheStore:
    def test_recovery_asks_the_one_home(self):
        from app.modules.recovery import router as rec
        assert rec.stored_id is stored_id

    def test_the_claim_guard_refuses_a_non_uuid_without_a_lookup(self, monkeypatch):
        from fastapi import HTTPException

        from app.modules.recovery import router as rec

        def boom(*a, **k):
            raise AssertionError("the gate asked the store about an id it cannot hold")

        monkeypatch.setattr(rec, "sb", boom)
        with pytest.raises(HTTPException) as e:
            rec._claim_or_404(boom, "org", "zzz-not-an-id")
        assert e.value.status_code == 404

    def test_the_refusal_is_the_same_one_an_unknown_claim_gets(self, monkeypatch):
        """No existence oracle: a claim id the column cannot hold and one that names nothing must be
        indistinguishable, or the status code tells an outsider which claim ids are real."""
        from fastapi import HTTPException

        from app.modules.recovery import router as rec

        class _Empty:
            def __getattr__(self, _n):
                return lambda *a, **k: self

            def execute(self):
                from types import SimpleNamespace
                return SimpleNamespace(data=[])

        with pytest.raises(HTTPException) as unknown:
            rec._claim_or_404(_Empty(), "org", "55c5df6e-0f26-4cca-967b-485bd629c678")

        def boom(*a, **k):
            raise AssertionError("asked the store")

        with pytest.raises(HTTPException) as malformed:
            rec._claim_or_404(boom, "org", "zzz-not-an-id")
        assert malformed.value.status_code == unknown.value.status_code
        assert str(malformed.value.detail) == str(unknown.value.detail)

    def test_a_storable_claim_id_is_still_put_to_the_store(self):
        """★ NO LOCKOUT ★ — the guard refuses a SHAPE, never a claim its owner may read."""
        from app.modules.recovery import router as rec

        asked = []

        class _One:
            def eq(self, column, value):
                asked.append((column, value))
                return self

            def __getattr__(self, _n):
                return lambda *a, **k: self

            def execute(self):
                from types import SimpleNamespace
                return SimpleNamespace(data=[{"id": "55c5df6e-0f26-4cca-967b-485bd629c678"}])

        row = rec._claim_or_404(_One(), "org", "55c5df6e-0f26-4cca-967b-485bd629c678")
        assert row["id"] == "55c5df6e-0f26-4cca-967b-485bd629c678"
        assert ("id", "55c5df6e-0f26-4cca-967b-485bd629c678") in asked
