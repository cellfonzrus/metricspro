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


class TestTheOneRaiser:
    """§CORE-105 — the refusal gets a home too.

    Every module wired before 2026-12-20 invented its own raiser, so wiring the next one meant
    writing the refusal again — and a module was only ever wired on the day an access-probe run
    landed on it. Run 355 swept the platform from the ADMIN direction and found ELEVEN record-keyed
    reads still crashing in six modules, three weeks after the predicate existed.
    """

    def test_a_storable_id_passes_through_silently(self):
        assert stored_id.refuse_if_unstorable(
            "55c5df6e-0f26-4cca-967b-485bd629c678", "not found") is None

    def test_an_unstorable_id_raises_the_routes_own_refusal(self):
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as e:
            stored_id.refuse_if_unstorable("123", "visit not found")
        assert e.value.status_code == 404
        assert e.value.detail == "visit not found"

    def test_the_status_is_the_routes_own_so_a_403_route_still_answers_403(self):
        """A route that answers an unknown id 403 must answer this 403, or the status code becomes
        an existence oracle — the very thing §CORE-71 exists to close."""
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as e:
            stored_id.refuse_if_unstorable("123", "you are not a member", status=403)
        assert e.value.status_code == 403

    def test_an_undeclared_kind_is_refused_rather_than_vouched_for(self):
        from fastapi import HTTPException
        with pytest.raises(HTTPException):
            stored_id.refuse_if_unstorable("55c5df6e-0f26-4cca-967b-485bd629c678", "no",
                                           kind="int8")

    def test_the_predicate_stays_total_and_silent(self):
        """The raiser is a SECOND function on purpose: callers that must not raise (a chokepoint
        answering None so two callers keep their own wording) still have the silent predicate."""
        assert stored_id.can_name_a_stored_row("123") is False


class TestRun355Chokepoints:
    """Each of the six modules run 355 measured asks the one home, at a named chokepoint."""

    def test_approvals_answers_none_rather_than_asking_the_store(self):
        from app.modules.approvals import engine

        def boom(*a, **k):
            raise AssertionError("the store was asked about an id it cannot hold")

        assert engine.get_request("org", "123") is None          # never reaches `_sb`
        assert engine.stored_id is stored_id

    def test_remediation_refuses_the_shape_with_its_own_404(self):
        from fastapi import HTTPException
        from app.modules.remediation import router as rem

        def boom(*a, **k):
            raise AssertionError("the store was asked")

        with pytest.raises(HTTPException) as e:
            rem._request_row(boom, "org", "zzz-not-an-id")
        assert e.value.status_code == 404 and e.value.detail == "not found"

    def test_helpdesk_support_readers_refuse_the_shape(self):
        from fastapi import HTTPException
        from app.modules.helpdesk import router as hd
        for fn, detail in ((hd._load_case, "case not found"),
                           (hd._load_fix_request, "fix request not found")):
            with pytest.raises(HTTPException) as e:
                fn("123")
            assert e.value.status_code == 404 and e.value.detail == detail

    def test_storevisit_has_one_chokepoint_for_every_visit_keyed_route(self):
        from fastapi import HTTPException
        from app.modules.storevisit import router as sv
        assert sv._visit_id_or_404("55c5df6e-0f26-4cca-967b-485bd629c678") is None
        with pytest.raises(HTTPException) as e:
            sv._visit_id_or_404("{visit_id}")
        assert e.value.status_code == 404 and e.value.detail == "visit not found"

    def test_commcalc_prospect_and_data_source_chokepoints_refuse_the_shape(self):
        from fastapi import HTTPException
        from app.modules.commcalc import router as cc

        def boom(*a, **k):
            raise AssertionError("the store was asked")

        with pytest.raises(HTTPException) as prospect:
            cc._prospect_row(boom, "org", "abc")
        assert prospect.value.status_code == 404

        with pytest.raises(HTTPException) as source:
            cc._data_source_id_or_404("abc")
        assert source.value.status_code == 404
        assert source.value.detail == "That login was not found for this company."

    def test_a_malformed_and_an_unknown_id_are_indistinguishable(self):
        """§CORE-71's whole point, re-proved at the new chokepoints: the answer to "that is not a
        uuid" and to "no such row" must be byte-identical, or the error is an oracle."""
        from fastapi import HTTPException
        from app.modules.remediation import router as rem

        class _Empty:
            def __getattr__(self, _n):
                return lambda *a, **k: self

            def execute(self):
                from types import SimpleNamespace
                return SimpleNamespace(data=[])

        with pytest.raises(HTTPException) as unknown:
            rem._request_row(_Empty(), "org", "55c5df6e-0f26-4cca-967b-485bd629c678")
        with pytest.raises(HTTPException) as malformed:
            rem._request_row(_Empty(), "org", "123")
        assert unknown.value.status_code == malformed.value.status_code
        assert str(unknown.value.detail) == str(malformed.value.detail)
