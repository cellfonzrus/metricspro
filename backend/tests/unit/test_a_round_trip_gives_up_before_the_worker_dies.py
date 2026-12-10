"""A DATABASE ROUND TRIP MUST GIVE UP LONG BEFORE THE WORKER DOES — §CORE-74.7.

OWNER DIRECTIVE 2026-12-09, after the second evening outage in two days: *"The platform went down
again today and people are complain they cannot submit closing"*.

THE DEFECT, measured in the project's own logs. The Supabase client waited `SUPABASE_HTTP_TIMEOUT`
= **120s** for one round trip, and `backend/Dockerfile` kills a worker at `--timeout` = **120s**.
The same number on both sides is the worst possible pairing:

  * the round trip can never time out FIRST, so the worker is always killed instead — and a killed
    worker cannot say why, so the screen falls through to its empty-state copy and reads as missing
    data rather than as a failure (the §COMMCALC-103.7 class, now at the transport);
  * while it waits, it holds one of PostgREST's **31** database connections (§CORE-74). Five such
    requests occupy a sixth of the platform's entire database capacity for two minutes, which is
    how a slow database becomes a dead till.

THE CLASS: *a wait with no budget shorter than the waiter's own life is not a timeout.* So the
budget is declared once, in the one capacity home, derived from the worker timeout, and every round
trip is stamped with it; a job that really is off the request DECLARES itself and gets the long one.

These tests are the failing-first half: written against the API below before it existed.
"""
import threading

import httpx
import pytest

from app.core import capacity as cap
from app.core import db_resilience as dbr


# ── THE PURE DECISION: what may one round trip wait? ─────────────────────────────────────────────
class TestTheBudgetIsDerivedAndStrictlySmaller:
    def test_an_interactive_round_trip_gives_up_before_the_worker_is_killed(self):
        assert cap.round_trip_timeout_s("interactive") < cap.WORKER_TIMEOUT_S

    def test_even_the_retry_fits_inside_the_worker(self):
        # `RetryOnDisconnectTransport` may replay a GET once, so the worst case is two waits. If
        # two did not fit, the retry itself would be what kills the worker.
        assert cap.attempts_fit_in_worker("interactive", attempts=2) is True

    def test_a_background_round_trip_is_not_tightened_by_this_change(self):
        # Nothing about a declared background job changes: it keeps today's 120s. This change only
        # ever TIGHTENS the interactive path, so it cannot break a screen that works today.
        assert cap.round_trip_timeout_s("background") == float(cap.WORKER_TIMEOUT_S)

    def test_the_budget_is_derived_from_the_worker_timeout_not_spelled_again(self, monkeypatch):
        before = cap.round_trip_timeout_s("interactive")
        monkeypatch.setattr(cap, "WORKER_TIMEOUT_S", cap.WORKER_TIMEOUT_S * 2)
        assert cap.round_trip_timeout_s("interactive") == before * 2

    def test_an_undeclared_kind_raises_rather_than_falling_back(self):
        # A default here would be the §CORE-49.10 defect in another dress: a caller that has not
        # said which kind of work it is doing must not be able to get an answer.
        for bad in ("", None, "report", "INTERACTIVE ", "long"):
            with pytest.raises(ValueError):
                cap.round_trip_timeout_s(bad)

    def test_the_budget_is_reported_where_capacity_describes_itself(self):
        d = cap.describe(workers=4)
        assert d["round_trip_timeout_s"] == cap.round_trip_timeout_s("interactive")
        assert d["worker_timeout_s"] == cap.WORKER_TIMEOUT_S


# ── WHICH KIND OF WORK AM I? ─────────────────────────────────────────────────────────────────────
class TestTheKindIsDeclaredAndNeverGuessed:
    def test_an_ordinary_request_is_interactive_without_saying_so(self):
        assert dbr.round_trip_kind() == "interactive"

    def test_a_job_off_the_request_declares_itself(self):
        with dbr.long_running("month review pack build"):
            assert dbr.round_trip_kind() == "background"
        assert dbr.round_trip_kind() == "interactive"

    def test_the_declaration_is_restored_even_when_the_job_raises(self):
        with pytest.raises(RuntimeError):
            with dbr.long_running("a tick that fails"):
                raise RuntimeError("the tick failed")
        assert dbr.round_trip_kind() == "interactive"

    def test_nesting_restores_the_outer_declaration(self):
        with dbr.long_running("outer"):
            with dbr.long_running("inner"):
                assert dbr.round_trip_kind() == "background"
            assert dbr.round_trip_kind() == "background"
        assert dbr.round_trip_kind() == "interactive"

    def test_a_thread_started_inside_the_declaration_does_not_inherit_it(self):
        # The safe direction: a thread must ASK for the long budget itself. A poller that inherited
        # it silently would be the "default with house words behind it" trap at the transport.
        seen = []
        with dbr.long_running("a build"):
            t = threading.Thread(target=lambda: seen.append(dbr.round_trip_kind()))
            t.start()
            t.join()
        assert seen == ["interactive"]


# ── THE STAMP: every round trip carries its budget ───────────────────────────────────────────────
class _NeverAnswers(httpx.BaseTransport):
    """Stands in for a wedged database: records what it was asked to wait, then times out."""

    def __init__(self):
        self.seen = []

    def handle_request(self, request):
        self.seen.append(dict(request.extensions.get("timeout") or {}))
        raise httpx.ReadTimeout("the database did not answer", request=request)


def _request(method="GET", path="/rest/v1/raw_mi"):
    return httpx.Request(method, "https://example.invalid" + path)


class TestTheStampAndWhatHappensWhenItExpires:
    def test_an_ordinary_round_trip_is_stamped_with_the_interactive_budget(self):
        inner = _NeverAnswers()
        t = dbr.RetryOnDisconnectTransport(inner)
        with pytest.raises(dbr.DatabaseUnavailable):
            t.handle_request(_request())
        want = dbr.round_trip_timeout("interactive")
        assert inner.seen[0] == {"connect": want, "read": want, "write": want, "pool": want}

    def test_a_declared_background_round_trip_is_stamped_with_the_long_budget(self):
        inner = _NeverAnswers()
        t = dbr.RetryOnDisconnectTransport(inner)
        with dbr.long_running("the poller's scan"):
            with pytest.raises(dbr.DatabaseUnavailable):
                t.handle_request(_request())
        assert inner.seen[0]["read"] == dbr.round_trip_timeout("background")
        assert inner.seen[0]["read"] > dbr.round_trip_timeout("interactive")

    def test_a_timeout_is_a_503_that_names_the_budget_not_a_masked_500(self):
        t = dbr.RetryOnDisconnectTransport(_NeverAnswers())
        with pytest.raises(dbr.DatabaseUnavailable) as e:
            t.handle_request(_request())
        err = e.value
        assert err.status_code == 503
        assert str(int(dbr.round_trip_timeout("interactive"))) in err.detail
        assert "system error occurred" not in err.detail
        assert err.headers.get("Retry-After") == "1"

    def test_a_timed_out_read_is_never_replayed(self):
        # A timeout can mean the server IS still working. Replaying it doubles the load during the
        # exact window where the pool is already starved — the pre-existing policy, re-proved here
        # because the stamp now makes timeouts a routine outcome rather than an exotic one.
        inner = _NeverAnswers()
        t = dbr.RetryOnDisconnectTransport(inner)
        with pytest.raises(dbr.DatabaseUnavailable):
            t.handle_request(_request())
        assert len(inner.seen) == 1

    def test_a_timed_out_write_says_it_may_already_have_been_applied(self):
        t = dbr.RetryOnDisconnectTransport(_NeverAnswers())
        with pytest.raises(dbr.DatabaseUnavailable) as e:
            t.handle_request(_request("POST", "/rest/v1/daily_closing"))
        assert "may already have been applied" in e.value.detail

    def test_the_timeout_is_counted_where_operations_can_see_it(self):
        dbr.reset_pool_stats()
        t = dbr.RetryOnDisconnectTransport(_NeverAnswers())
        with pytest.raises(dbr.DatabaseUnavailable):
            t.handle_request(_request())
        assert dbr.pool_stats()["timed_out"] == 1

    def test_the_path_is_named_but_never_the_query_string(self):
        # Filters carry org_id and email addresses, and this string reaches a user and the logs.
        t = dbr.RetryOnDisconnectTransport(_NeverAnswers())
        req = httpx.Request("GET", "https://example.invalid/rest/v1/app_users?email=eq.a@b.com")
        with pytest.raises(dbr.DatabaseUnavailable) as e:
            t.handle_request(req)
        assert "/rest/v1/app_users" in e.value.detail and "a@b.com" not in e.value.detail


class TestTheClientTheAppReallyBuilds:
    def test_the_pool_default_is_the_interactive_budget_on_all_four_axes(self):
        c = dbr.build_pool_client("https://example.invalid")
        want = dbr.round_trip_timeout("interactive")
        assert (c.timeout.connect, c.timeout.read, c.timeout.write, c.timeout.pool) == \
            (want, want, want, want)
        c.close()

    def test_the_escape_hatch_still_wins(self, monkeypatch):
        monkeypatch.setenv("SUPABASE_HTTP_TIMEOUT", "7")
        assert dbr.round_trip_timeout("interactive") == 7.0
        # …and the background budget is NOT narrowed by the interactive escape hatch.
        assert dbr.round_trip_timeout("background") == float(cap.WORKER_TIMEOUT_S)
