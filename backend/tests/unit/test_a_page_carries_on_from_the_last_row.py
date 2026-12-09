"""A PAGE CARRIES ON FROM THE LAST ROW — it does not count from the start again (§CORE-05.4).

MEASURED LIVE 2026-12-09, after migration 1153 put the `(org_id, period, id)` index on `raw_mi`:

    page 2   (`order by id offset 1000`)   →   Index Scan, no sort,            5.8 ms
    page 41  (`order by id offset 40000`)  →   Bitmap scan + external merge
                                               Sort on DISK, 41,000 rows read
                                               to return 1,000,                 77 ms

THE CLASS, not the instance: **`OFFSET n` asks the database to produce and throw away n rows, so the
cost of reading a feed grows with the SQUARE of its size and no index can fix it.** November's
`raw_mi` is 46,099 rows for one tenant — 46 pages, the last of which re-walks 45,000 rows. At the
owner's 1,000 stores that is pages in the thousands, each one costlier than the last.

The fix is the ordinary one for a keyed feed: remember the last row's key and ask for rows AFTER it
(`where id > :last order by id limit 1000`), which is a fresh index seek every time — the same cost
on page 1,000 as on page 1, and it reads each row exactly once.

WHAT MUST STAY TRUE, and is what these tests are about. Keyset paging is only correct when the key
is UNIQUE and is the ONLY thing the rows are ordered by:

  · a key with ties SKIPS every row sharing the boundary value — worse than slow, wrong;
  · if the rows come back ordered by something else first, `id > last` is not "the next page";
  · a narrow `select` that does not name the key cannot carry a cursor at all (and 30-odd call
    sites here select four columns by name).

So the module decides from the DATA, never from a caller's promise: it carries on from the last key
when it can see that the page is key-sorted and the key is the module's own declared unique key, and
otherwise it pages by offset exactly as before. Both answers are the same rows in the same order —
the only difference is the speed — which is why a fallback is honest here and never a silent
degrade. The lock is `harness_feed_read_lock.py` §E.
"""
import pytest

from app.modules.core import feed_read as FR


class FakeResp:
    def __init__(self, data):
        self.data = data


class FakeRequest:
    """The one piece of the real builder the module introspects: its query string. Verified against
    postgrest 2.34.0, where `.order('period')` puts `order='period.asc'` on `request.params`."""

    def __init__(self):
        self.params: dict = {}


class FakeQuery:
    """Models a postgrest builder closely enough to tell the two paging shapes apart: `.order()`
    appends, `.gt()` filters, `.limit()` takes a prefix, `.range()` takes a window."""

    def __init__(self, table):
        self.t = table
        self.orders: list = []
        self.after = None
        self.lim = None
        self.win = None
        self.request = FakeRequest()

    @property
    def _params(self) -> dict:
        req = getattr(self, "request", None)
        return getattr(req, "params", {}) if req is not None else {}

    def order(self, column, desc=False):
        self.orders.append(column)
        prev = self._params.get("order")
        term = f"{column}.{'desc' if desc else 'asc'}"
        self._params["order"] = f"{prev},{term}" if prev else term
        self.t.log.append(("order", column))
        return self

    def gt(self, column, value):
        self.after = (column, value)
        self._params[column] = f"gt.{value}"
        self.t.log.append(("gt", column, value))
        return self

    def limit(self, size):
        self.lim = size
        self._params["limit"] = str(size)
        self.t.log.append(("limit", size))
        return self

    def range(self, a, b):
        self.win = (a, b)
        self.t.log.append(("range", a, b))
        return self

    def execute(self):
        body = self.t.ordered(self.orders)
        if self.after:
            col, val = self.after
            # `key > value` is NULL for a null key, so Postgres excludes that row. The fake must do
            # the same or it would hide the one shape a cursor cannot see (see the module docstring).
            body = [r for r in body if r.get(col) is not None and r.get(col) > val]
            self.t.rows_scanned += 0            # a seek: the skipped rows are never produced
        served = body
        if self.win:
            a, b = self.win
            self.t.rows_scanned += b + 1        # OFFSET produces and discards everything before it
            served = body[a:b + 1]
        elif self.lim is not None:
            self.t.rows_scanned += min(self.lim, len(body))
            served = body[:self.lim]
        self.t.pages += 1
        return FakeResp(served)


class FakeTable:
    def __init__(self, rows, pre_order=None):
        self.rows = list(rows)
        self.pre_order = pre_order
        self.pages = 0
        self.rows_scanned = 0
        self.log: list = []

    def ordered(self, orders):
        keys = orders or []
        if not keys:
            return list(self.rows)
        # Postgres sorts NULLs LAST on an ascending order and never errors on them.
        def _sort_key(r):
            out = []
            for c in keys:
                v = r.get(c)
                out.append((1, "") if v is None else (0, v))
            return tuple(out)
        return sorted(self.rows, key=_sort_key)

    def factory(self):
        def _make():
            q = FakeQuery(self)
            return q.order(self.pre_order) if self.pre_order else q
        return _make


def rows_of(n, key="id", start=0):
    return [{key: i, "period": "November 2026", "v": i * 2} for i in range(start, start + n)]


class TestTheCursorReplacesTheOffset:
    def test_every_row_arrives_exactly_once_and_in_order(self):
        t = FakeTable(rows_of(2500))
        got = FR.read_all(t.factory(), page=1000)
        assert [r["id"] for r in got] == list(range(2500))

    def test_the_second_page_asks_for_rows_after_the_first_ones_last_id(self):
        t = FakeTable(rows_of(2500))
        FR.read_all(t.factory(), page=1000)
        assert ("gt", "id", 999) in t.log, t.log

    def test_no_page_is_cut_with_an_offset(self):
        t = FakeTable(rows_of(2500))
        FR.read_all(t.factory(), page=1000)
        assert not [c for c in t.log if c[0] == "range"], t.log

    def test_a_deep_feed_reads_each_row_once_instead_of_once_per_page(self):
        # 50 pages of 1,000. Offset paging produces 1,000 + 2,000 + … + 50,000 = 1,275,000 rows to
        # serve 50,000. This is the 77 ms measured on page 41 of November's raw_mi.
        deep = FakeTable(rows_of(50_000))
        FR.read_all(deep.factory(), page=1000)
        assert deep.rows_scanned == 50_000, (
            f"{deep.rows_scanned} rows produced to serve 50,000 — the offset is still being counted")

    def test_the_page_size_is_the_only_limit_ever_asked_for(self):
        t = FakeTable(rows_of(1500))
        FR.read_all(t.factory(), page=500)
        assert {c[1] for c in t.log if c[0] == "limit"} == {500}

    def test_the_order_is_applied_before_the_window_on_every_page(self):
        t = FakeTable(rows_of(1200))
        FR.read_all(t.factory(), page=1000)
        for i, call in enumerate(t.log):
            if call[0] == "limit":
                assert any(c[0] == "order" for c in t.log[:i]), t.log

    def test_a_feed_that_is_an_exact_multiple_of_the_page_ends_on_an_empty_page(self):
        t = FakeTable(rows_of(2000))
        got = FR.read_all(t.factory(), page=1000)
        assert len(got) == 2000 and t.pages == 3

    def test_an_empty_feed_is_an_empty_list(self):
        assert FR.read_all(FakeTable([]).factory()) == []

    def test_a_feed_shorter_than_one_page_costs_one_read(self):
        t = FakeTable(rows_of(12))
        assert len(FR.read_all(t.factory())) == 12 and t.pages == 1

    def test_ids_that_are_strings_page_the_same_way(self):
        rows = [{"id": f"{i:05d}", "v": i} for i in range(2500)]
        t = FakeTable(rows)
        got = FR.read_all(t.factory(), page=1000)
        assert [r["id"] for r in got] == [f"{i:05d}" for i in range(2500)]


class TestItFallsBackRatherThanAnswerWrongly:
    """Each of these is a shape where a cursor would skip or repeat rows. The read must still be
    complete and in order — by offset, as it was before this change."""

    def test_rows_that_do_not_carry_the_key_are_paged_by_offset(self):
        narrow = [{"amount": i} for i in range(2500)]           # a `select('amount')` call site
        t = FakeTable(narrow)
        got = FR.read_all(t.factory(), page=1000)
        assert len(got) == 2500
        assert [c for c in t.log if c[0] == "range"], "a keyless page cannot carry a cursor"

    def test_a_page_ordered_by_something_else_first_is_paged_by_offset(self):
        # The caller's own order wins at the database, so `id > last` is not "the next page".
        rows = [{"id": i, "period": "2026-%02d" % (1 + i % 9)} for i in range(2500)]
        t = FakeTable(rows, pre_order="period")
        got = FR.read_all(t.factory(), page=1000)
        ids = [r["id"] for r in got]
        assert len(ids) == 2500 and len(set(ids)) == 2500
        assert [c for c in t.log if c[0] == "range"], "a composite order cannot carry an id cursor"

    def test_a_key_that_may_have_ties_is_paged_by_offset(self):
        # `order='period'` is not the module's declared unique key: ties at the page boundary would
        # drop every row sharing the boundary value.
        rows = [{"period": "2026-%02d" % (1 + i % 9), "v": i} for i in range(2500)]
        t = FakeTable(rows)
        got = FR.read_all(t.factory(), page=1000, order="period")
        assert len(got) == 2500
        assert [c for c in t.log if c[0] == "range"]
        assert not [c for c in t.log if c[0] == "gt"]

    def test_a_null_key_seen_in_a_page_stops_the_cursor(self):
        """Defence in depth. `ORDER_KEY` is the primary key of every table read through this module,
        so it cannot be null; but a cursor on a null key would exclude that row from every later
        page (`id > x` is NULL, not true), and silently losing a row is the one thing this module
        exists to prevent. A null anywhere in a page it can SEE therefore ends the cursor."""
        rows = rows_of(2500)
        rows[10]["id"] = None

        class NullsFirst(FakeTable):
            def ordered(self, orders):           # a backend that sorts nulls first, as DESC does
                if not orders:
                    return list(self.rows)
                return sorted(self.rows, key=lambda r: (0, 0) if r.get(orders[0]) is None
                              else (1, r[orders[0]]))

        t = NullsFirst(rows)
        got = FR.read_all(t.factory(), page=1000)
        assert len(got) == 2500
        assert [c for c in t.log if c[0] == "range"], "a null key cannot carry a cursor"

    def test_the_fallback_returns_the_same_rows_as_the_cursor_would(self):
        keyed = FR.read_all(FakeTable(rows_of(2500)).factory(), page=1000)
        offset = FR.read_all(FakeTable(rows_of(2500)).factory(), page=1000, order="period")
        assert [r["v"] for r in keyed] == [r["v"] for r in offset]

    def test_a_builder_it_cannot_read_pages_by_offset(self):
        """The decision rests on the REQUEST, so a builder that cannot say what it orders by gets
        the slow shape rather than the benefit of the doubt."""
        class Opaque(FakeQuery):
            def __init__(self, table):
                super().__init__(table)
                del self.request

        class OpaqueTable(FakeTable):
            def factory(self):
                return lambda: Opaque(self)

        t = OpaqueTable(rows_of(2500))
        got = FR.read_all(t.factory(), page=1000)
        assert len(got) == 2500
        assert [c for c in t.log if c[0] == "range"] and not [c for c in t.log if c[0] == "gt"]


class TestItStillRefusesWhatItAlwaysRefused:
    def test_a_read_with_no_order_key_is_refused(self):
        with pytest.raises(FR.IncompleteRead) as e:
            FR.read_all(FakeTable(rows_of(10)).factory(), order="")
        assert "stable order" in str(e.value)

    def test_a_failed_page_raises_rather_than_returning_a_short_feed(self):
        class Boom(FakeTable):
            def ordered(self, orders):
                if self.pages >= 1:
                    raise RuntimeError("backend said no")
                return super().ordered(orders)

        with pytest.raises(FR.IncompleteRead) as e:
            FR.read_all(Boom(rows_of(2500)).factory(), page=1000)
        assert "1000 rows" in str(e.value) or "after 1000" in str(e.value)

    def test_a_backend_that_never_runs_out_of_pages_raises(self, monkeypatch):
        monkeypatch.setattr(FR, "MAX_PAGES", 3)

        class Endless(FakeTable):
            def ordered(self, orders):
                return rows_of(10, start=self.pages * 10)

        with pytest.raises(FR.IncompleteRead) as e:
            FR.read_all(Endless([]).factory(), page=10)
        assert "partial feed" in str(e.value)

    def test_there_is_still_no_row_ceiling_to_pass(self):
        import inspect
        assert "limit=" not in str(inspect.signature(FR.read_all))
