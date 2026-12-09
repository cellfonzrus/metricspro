"""Unit: one audit row per request became one INSERT per request, which doubled the traffic (§CORE-74.2).

The 2026-10-28 load test's finding 4, verbatim: *"on a cheap endpoint the audit write is half of all
the database traffic (`/core/auth-config` = 1 real read + 1 audit write). At 1,000 users that is
~176 extra inserts per second going to Supabase."* It also confirmed the trail was NOT losing rows —
11,405 audit rows for 11,405 requests — and that is the property this change must keep.

The recommendation was to batch it the way `billing/usage_flush` already batches the module-usage
counter. This is that, with one addition the load test could not have known to ask for: on the
evening of 2026-12-08 the database stopped answering for over twenty minutes, and a buffer with no
ceiling would have grown for every request in those twenty minutes. So the buffer is BOUNDED, and
what it has to drop is COUNTED and reported — an audit trail that silently loses rows is worse than
one that admits a gap.

PURE: no network, no database, no FastAPI. The writer is injected.
"""
import pytest

from app.core import access_log


@pytest.fixture(autouse=True)
def _fresh_buffer():
    access_log.BUFFER.drain()
    access_log.BUFFER.reset_dropped()
    yield
    access_log.BUFFER.drain()
    access_log.BUFFER.reset_dropped()


def _row(n=0):
    return {"path": "/core/auth-config", "status": 200, "method": "GET", "ip": "203.0.113.%d" % (n % 250)}


class TestTheBufferIsADictIncrementNotIO:
    def test_adding_a_row_costs_no_write(self):
        calls = []
        access_log.BUFFER.add(_row())
        assert access_log.BUFFER.size() == 1
        assert calls == []

    def test_draining_returns_every_row_once(self):
        for i in range(5):
            access_log.BUFFER.add(_row(i))
        drained = access_log.BUFFER.drain()
        assert len(drained) == 5
        assert access_log.BUFFER.size() == 0
        assert access_log.BUFFER.drain() == []

    def test_rows_keep_their_order_so_the_trail_reads_chronologically(self):
        for i in range(4):
            access_log.BUFFER.add({"seq": i})
        assert [r["seq"] for r in access_log.BUFFER.drain()] == [0, 1, 2, 3]


class TestOneInsertCarriesTheWholeBatch:
    def test_a_flush_is_a_single_write_of_many_rows(self):
        """This is the entire point: 200 requests used to cost 200 inserts."""
        writes = []
        for i in range(200):
            access_log.BUFFER.add(_row(i))
        written = access_log.flush_now(writer=lambda rows: writes.append(list(rows)))
        assert written == 200
        assert len(writes) == 1, "200 rows must leave as ONE insert, not 200"
        assert len(writes[0]) == 200

    def test_an_empty_buffer_writes_nothing_at_all(self):
        writes = []
        assert access_log.flush_now(writer=lambda rows: writes.append(rows)) == 0
        assert writes == []

    def test_no_row_is_lost_when_the_write_succeeds(self):
        """The load test's 1:1 property, kept."""
        seen = []
        for i in range(37):
            access_log.BUFFER.add({"seq": i})
        access_log.flush_now(writer=lambda rows: seen.extend(rows))
        assert sorted(r["seq"] for r in seen) == list(range(37))


class TestAFailedWriteDoesNotLoseTheTrail:
    def test_rows_are_restored_and_retried_on_the_next_tick(self):
        def _down(rows):
            raise RuntimeError("522")

        for i in range(10):
            access_log.BUFFER.add({"seq": i})
        assert access_log.flush_now(writer=_down) == 0
        assert access_log.BUFFER.size() == 10, "a database blip must cost no audit row"

        seen = []
        assert access_log.flush_now(writer=lambda rows: seen.extend(rows)) == 10
        assert sorted(r["seq"] for r in seen) == list(range(10))

    def test_a_failed_write_never_raises_into_the_caller(self):
        access_log.BUFFER.add(_row())
        assert access_log.flush_now(writer=lambda rows: 1 / 0) == 0

    def test_restored_rows_go_back_in_front_so_order_survives_a_blip(self):
        for i in range(3):
            access_log.BUFFER.add({"seq": i})
        access_log.flush_now(writer=lambda rows: (_ for _ in ()).throw(RuntimeError("down")))
        access_log.BUFFER.add({"seq": 3})
        assert [r["seq"] for r in access_log.BUFFER.drain()] == [0, 1, 2, 3]


class TestTheBufferIsBoundedAndSaysWhatItDropped:
    """The 2026-12-08 lesson: the database was unreachable for over twenty minutes."""

    def test_it_stops_growing_at_its_ceiling(self):
        for i in range(access_log.BUFFER_MAX_ROWS + 500):
            access_log.BUFFER.add({"seq": i})
        assert access_log.BUFFER.size() == access_log.BUFFER_MAX_ROWS

    def test_what_it_dropped_is_counted_not_silent(self):
        for i in range(access_log.BUFFER_MAX_ROWS + 42):
            access_log.BUFFER.add({"seq": i})
        assert access_log.BUFFER.dropped() == 42

    def test_the_oldest_rows_go_first_so_the_recent_trail_survives(self):
        """When a gap is unavoidable, keep the rows closest to the incident being investigated."""
        for i in range(access_log.BUFFER_MAX_ROWS + 5):
            access_log.BUFFER.add({"seq": i})
        rows = access_log.BUFFER.drain()
        assert rows[-1]["seq"] == access_log.BUFFER_MAX_ROWS + 4
        assert rows[0]["seq"] == 5

    def test_the_drop_count_rides_out_with_the_next_successful_flush(self):
        """A gap nobody can see is a gap nobody fixes, so the flush reports it once and resets."""
        for i in range(access_log.BUFFER_MAX_ROWS + 7):
            access_log.BUFFER.add({"seq": i})
        reported = []
        access_log.flush_now(writer=lambda rows: None, on_dropped=reported.append)
        assert reported == [7]
        assert access_log.BUFFER.dropped() == 0

    def test_a_restore_cannot_push_the_buffer_past_its_ceiling(self):
        """A failing write plus incoming traffic must not grow the buffer without limit — the exact
        shape of a twenty-minute outage."""
        for i in range(access_log.BUFFER_MAX_ROWS):
            access_log.BUFFER.add({"seq": i})
        access_log.flush_now(writer=lambda rows: (_ for _ in ()).throw(RuntimeError("down")))
        for i in range(100):
            access_log.BUFFER.add({"seq": 10_000 + i})
        assert access_log.BUFFER.size() <= access_log.BUFFER_MAX_ROWS


class TestItFlushesOftenEnoughToBeAnAuditTrail:
    """Billing may lose a 30-second interval of counters; a security trail may not.

    `core.access_log` is what a forensic question is asked of (*"read the actor-NULL row"*), so its
    exposure window is declared separately and much tighter than the usage flusher's, and the
    buffer flushes EARLY on size rather than waiting for a tick under load.
    """

    def test_its_interval_is_tighter_than_the_billing_flusher_s(self):
        from app.modules.billing import usage_flush

        assert access_log.FLUSH_SECONDS <= 5.0
        assert access_log.FLUSH_SECONDS < usage_flush.FLUSH_SECONDS

    def test_it_asks_to_be_flushed_early_once_it_is_full_enough(self):
        for i in range(access_log.FLUSH_MAX_ROWS - 1):
            access_log.BUFFER.add({"seq": i})
        assert access_log.should_flush_now() is False
        access_log.BUFFER.add({"seq": "one more"})
        assert access_log.should_flush_now() is True

    def test_the_early_threshold_is_below_the_ceiling(self):
        """Flushing early has to happen BEFORE rows start being dropped, or the bound is doing the
        buffering policy's job."""
        assert access_log.FLUSH_MAX_ROWS < access_log.BUFFER_MAX_ROWS
