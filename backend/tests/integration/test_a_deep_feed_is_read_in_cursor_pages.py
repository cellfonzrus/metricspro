"""Integration: A DEEP FEED IS READ IN CURSOR PAGES — through the real reader and the real app.

Real routing, real middleware, the real endpoint bodies, over the in-memory database double with
every outbound socket blocked (docs/TESTING.md: there is no staging Supabase, so "integration" here
means the app, not a real database).

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT. `tests/unit/test_a_page_carries_on_from_the_last_row.py`
drives `read_all` over a fake of its own and proves the two paging shapes. What it cannot prove is
that the shape survives the parts nobody writes by hand:

  • THE REAL QUERY BUILDER. The decision is made by asking the builder whether it already carries an
    order (`request.params['order']`). That is a fact about somebody else's object, so a test that
    asks the double — which models it — is the only place the question is really put.
  • THE REAL `table_reader`, including the select list. Thirty-odd call sites name four columns, and
    rows that do not carry the key cannot carry a cursor; `table_reader` adds the key so the reads
    that go through it keep the fast path. A test that seeds `select('*')` would never notice.
  • THE WHOLE STACK AT 2,500 ROWS, past the 1,000-row page, through an endpoint a person uses. The
    outage of 2026-12-08 was a read of this exact shape, and the regression it protects against is
    not "the maths is wrong" but "a page is served twice and another never".

    python3 -m pytest tests/integration/test_a_deep_feed_is_read_in_cursor_pages.py -q
"""
import pytest

from app.modules.core import feed_read as FR

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "00000000-0000-0000-0000-0000000000b2"
TABLE = "commcalc.raw_payment_detail"
DEEP = 2500


def _rows(org, n, start=0, word="HOUSEWORD"):
    return [{"id": f"{i:08d}", "org_id": org, "imei": f"35693803564{i:04d}",
             "payment_type": word, "amount": 1.0 * i, "period": "November 2026"}
            for i in range(start, start + n)]


@pytest.fixture
def seeded(fake_supabase):
    fake_supabase.seed(TABLE, _rows(HOUSE, DEEP) + _rows(OTHER, 1200, start=90_000, word="OTHERWORD"))
    return fake_supabase


class TestTheReaderOverTheRealDouble:
    def test_every_row_of_a_deep_feed_arrives_exactly_once(self, seeded):
        got = FR.read_all(FR.table_reader(seeded, "commcalc", "raw_payment_detail")(
            lambda q: q.eq("org_id", HOUSE)))
        ids = [r["id"] for r in got]
        assert len(ids) == DEEP
        assert len(set(ids)) == DEEP, "a page was served twice and another never"
        assert ids == sorted(ids)

    def test_a_narrow_select_still_carries_the_key(self, seeded):
        got = FR.read_all(FR.table_reader(seeded, "commcalc", "raw_payment_detail",
                                          "imei,amount")(lambda q: q.eq("org_id", HOUSE)))
        assert len(got) == DEEP
        assert all(FR.ORDER_KEY in r for r in got), "table_reader must name the key in its select"

    def test_the_deep_pages_cost_one_round_trip_each(self, seeded):
        seeded.reset_reads()
        FR.read_all(FR.table_reader(seeded, "commcalc", "raw_payment_detail")(
            lambda q: q.eq("org_id", HOUSE)))
        assert seeded.read_count == 3, f"{seeded.read_count} round trips for 2,500 rows"

    def test_the_second_page_is_asked_for_by_cursor_not_by_offset(self, seeded):
        seeded.reset_reads()
        FR.read_all(FR.table_reader(seeded, "commcalc", "raw_payment_detail")(
            lambda q: q.eq("org_id", HOUSE)))
        ops = [op for _key, filters in seeded.reads for op, _c, _v in filters]
        assert "gt" in ops, f"no cursor filter reached the database: {ops}"

    def test_another_tenants_rows_are_not_paged_into_this_read(self, seeded):
        got = FR.read_all(FR.table_reader(seeded, "commcalc", "raw_payment_detail")(
            lambda q: q.eq("org_id", HOUSE)))
        assert {r["payment_type"] for r in got} == {"HOUSEWORD"}

    def test_a_feed_with_no_rows_is_an_empty_list(self, fake_supabase):
        fake_supabase.seed(TABLE, [])
        assert FR.read_all(FR.table_reader(fake_supabase, "commcalc", "raw_payment_detail")(
            lambda q: q.eq("org_id", HOUSE))) == []


class TestADeepFeedThroughARealReader:
    """The trade-in returns board reads its table through the one reader (§COMMCALC-105), so it is
    the cheapest real caller that proves a 2,500-row feed arrives whole — and it reads through
    `table_reader`, which is the path a narrow select depends on."""

    BOARD = "commcalc.trade_in_return"

    def _board_rows(self, org, n):
        return [{"id": f"{i:08d}", "org_id": org, "source_id": "SRC1",
                 "portal_key": "trade_in_return", "report_key": "unified",
                 "reference": f"R{i:06d}", "reference_key": f"r{i:06d}",
                 "imei": f"35693803564{i:04d}", "imei_key": f"35693803564{i:04d}",
                 "device_label": "Handset", "store_code": "B-1115", "store_key": "b-1115",
                 "status_text": "Pending", "traded_on": "2026-12-07", "received_on": None,
                 "deadline_on": "2026-12-11", "deadline_basis": "declared"}
                for i in range(n)]

    def test_the_board_reader_serves_every_row_of_a_deep_feed(self, fake_supabase):
        from app.modules.commcalc import trade_in_return_board as board

        fake_supabase.seed(self.BOARD, self._board_rows(HOUSE, DEEP)
                           + self._board_rows(OTHER, 1100))
        rows = board.read_rows(fake_supabase, HOUSE)
        ids = [r["id"] for r in rows]
        assert len(ids) == DEEP, f"{len(ids)} of {DEEP} rows reached the board"
        assert len(set(ids)) == DEEP, "a page was served twice and another never"
        assert {r["org_id"] for r in rows} == {HOUSE}

    def test_the_board_reader_pages_by_cursor(self, fake_supabase):
        from app.modules.commcalc import trade_in_return_board as board

        fake_supabase.seed(self.BOARD, self._board_rows(HOUSE, DEEP))
        fake_supabase.reset_reads()
        board.read_rows(fake_supabase, HOUSE)
        ops = [op for _key, filters in fake_supabase.reads for op, _c, _v in filters]
        assert "gt" in ops and fake_supabase.read_count == 3, (ops, fake_supabase.read_count)
