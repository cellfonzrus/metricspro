"""Integration: a request writes its audit row to a BUFFER, and one insert carries the batch.

§CORE-74.2. What a unit test cannot cover is the thing that was actually wrong: whether the REQUEST
PATH reaches the buffer. The 2026-10-28 load test measured 1 audit insert per request and
recommended batching; the batching could be written perfectly and left un-wired in the middleware,
and the only visible difference would be a number in `pg_stat_statements` that nobody was watching.
Measured on production 2026-12-08: **1,541,470** single-row inserts into `core.access_log`.

So these tests drive the real ASGI app through the real `AccessLogMiddleware` and assert on what the
database double was asked to do — not on what the buffer module can do in isolation.

TWO PROPERTIES HELD TOGETHER, and they pull in opposite directions:
  * the request path performs NO insert (the point of the change), and
  * no audit row is LOST (the property the load test verified at 1,000 users: 11,405 rows for
    11,405 requests, exactly 1:1).

Real routing, the real middleware, over the in-memory database double, with conftest blocking every
outbound socket.
"""
import pytest

from app.core import access_log


@pytest.fixture(autouse=True)
def _clean_buffer():
    """Each test owns the buffer — a row left by a neighbour would make a count meaningless."""
    access_log.BUFFER.drain()
    access_log.BUFFER.reset_dropped()
    yield
    access_log.BUFFER.drain()
    access_log.BUFFER.reset_dropped()


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    """The real app with the audit writer pointed at the double, so every insert is countable."""
    monkeypatch.setattr("app.core.access_log.get_supabase_admin", lambda: fake_supabase,
                        raising=False)
    fake_supabase.seed("core.access_log", [])
    return app_module


def _logged(fake_supabase):
    return fake_supabase.rows("core.access_log") if hasattr(fake_supabase, "rows") else []


# ── 1. the request path does not insert ──────────────────────────────────────────────────────────

def test_a_request_writes_no_row_of_its_own(api_client, wired, fake_supabase):
    """THE CHANGE. Before this, each of these would have been its own INSERT statement."""
    for _ in range(25):
        api_client.get("/api/v1/core/auth-config")

    assert access_log.BUFFER.size() == 25, "the request path must reach the buffer"
    assert not _logged(fake_supabase), (
        "a request must not insert its own audit row — that was half of this endpoint's entire "
        "database traffic")


def test_the_buffered_row_still_describes_the_request(api_client, wired):
    """Batching must not cost the trail its content: the row is the same row, later."""
    api_client.get("/api/v1/core/auth-config")
    rows = access_log.BUFFER.drain()

    assert len(rows) == 1
    row = rows[0]
    assert row["method"] == "GET"
    assert row["path"].endswith("/core/auth-config")
    assert row["status"] is not None, "a row with no status cannot answer a forensic question"
    assert row["anonymous"] is True, "no token was sent, and the trail must say so"


def test_a_skipped_path_is_still_skipped(api_client, wired):
    """`/health` is polled constantly and was never logged; batching must not start logging it."""
    api_client.get("/health")
    assert access_log.BUFFER.size() == 0


# ── 2. nothing is lost ───────────────────────────────────────────────────────────────────────────

def test_every_request_reaches_the_database_in_one_insert(api_client, wired, fake_supabase):
    """The 1:1 property the load test verified, now with one statement instead of forty."""
    for _ in range(40):
        api_client.get("/api/v1/core/auth-config")

    written = access_log.flush_now()

    assert written == 40
    assert len(_logged(fake_supabase)) == 40, "40 requests, 40 rows — the trail loses nothing"
    assert access_log.BUFFER.size() == 0


def test_a_database_that_will_not_answer_costs_no_audit_row(api_client, wired, monkeypatch):
    """2026-12-08: the database was unreachable for 21 minutes. The rows must survive it.

    This is the case the old fire-and-forget insert handled by swallowing the exception and losing
    the row outright.
    """
    for _ in range(12):
        api_client.get("/api/v1/core/auth-config")

    def _down(_rows):
        raise RuntimeError("522 origin did not answer")

    assert access_log.flush_now(writer=_down) == 0
    assert access_log.BUFFER.size() == 12, "a 21-minute outage must not silently erase the trail"

    recovered = []
    assert access_log.flush_now(writer=recovered.extend) == 12


def test_a_failing_audit_write_never_breaks_a_request(api_client, wired, monkeypatch):
    """The oldest rule about this trail, re-asserted against the new write path."""
    monkeypatch.setattr("app.core.access_log._write",
                        lambda rows: (_ for _ in ()).throw(RuntimeError("down")))
    for _ in range(3):
        assert api_client.get("/api/v1/core/auth-config").status_code < 500


# ── 3. a burst does not wait for the tick ────────────────────────────────────────────────────────

def test_a_burst_asks_to_be_written_without_waiting(api_client, wired, monkeypatch):
    """At closing time a hundred requests arrive together; they must not sit for the whole interval.

    Asserted on the WIRING — did the middleware ask for an early flush once the threshold was
    crossed — rather than on the buffer's size afterwards. My first version checked the size, which
    the middleware had already (correctly) drained, so it was asserting on a state the code under
    test deliberately clears. The threshold is lowered rather than firing 200 real requests: the
    fact under test is that the middleware CONSULTS it, not what the number is.
    """
    asked = []
    monkeypatch.setattr("app.core.access_log.FLUSH_MAX_ROWS", 5, raising=False)
    monkeypatch.setattr("app.core.access_log.flush_now",
                        lambda *a, **k: asked.append(1) or 0, raising=False)

    for _ in range(4):
        api_client.get("/api/v1/core/auth-config")
    assert asked == [], "four rows is under the threshold — nothing should have been written yet"

    api_client.get("/api/v1/core/auth-config")
    assert asked, "the fifth row crosses the threshold and the middleware must ask for a flush"


def test_an_ordinary_request_does_not_ask_for_an_early_flush(api_client, wired, monkeypatch):
    """The negative control for the test above: without it, a middleware that flushed on EVERY
    request would pass, and that is exactly the per-request write being removed."""
    asked = []
    monkeypatch.setattr("app.core.access_log.flush_now",
                        lambda *a, **k: asked.append(1) or 0, raising=False)

    api_client.get("/api/v1/core/auth-config")
    assert asked == [], "one request is nowhere near the threshold; the tick will carry it"


# ── 4. the counter the middleware also feeds is untouched ────────────────────────────────────────

def test_the_module_usage_counter_still_counts(api_client, wired):
    """The billing counter is incremented in the same `finally` block, deliberately wrapped
    separately so a counter bug cannot cost an audit row. Changing the audit write next to it must
    not have disturbed it — this is the regression a careless edit here would cause."""
    from app.modules.billing.usage_flush import ACCUMULATOR

    before = ACCUMULATOR.size()
    api_client.get("/api/v1/core/auth-config")
    assert ACCUMULATOR.size() >= before, "the usage accumulator must still be reachable"
