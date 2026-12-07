"""Unit: the Month Review pack, built OFF the request — the queue's own decisions.

Owner, 2026-12-07, shown three ways to get a complete four-month PDF for a tenant whose books cost
nearly a minute a month, chose **"Build it in the background"**: *"You press Download, it is
prepared and then delivered. Nothing is held up."*

WHY THERE IS A QUEUE AT ALL. `profit_by_store` costs ~2s a store — 55.1s a month on a 30-store
tenant — and gunicorn abandons a request after 120s (§COMMCALC-103.7 bounded the READ, so the screen
fills its columns in one month at a time). A DOCUMENT cannot be filled in month by month, so the PDF
needs the whole pack at once, and the only honest place to build it is off the request.

WHAT THIS MODULE DECIDES, all of it pure and clock-injected:

  · `job_key` — WHICH document is being asked for. The effective SCOPE is part of it, because a
    stored pack is a scoped document at rest: two managers of one tenant must never collect each
    other's. The key is not a capability either — the download re-checks the caller's bound — but a
    key that ignored the scope would make that check the only thing standing between them.
  · `claimable` — may THIS process start building this row? Exactly one may, across gunicorn
    workers, and a build that died must become claimable again or the download waits for ever.
  · `view` — what the person pressing Download is told, in words, at every stage.
  · `is_fresh` — may a finished pack serve a new download, or has the window moved on?

    python3 -m pytest tests/unit/test_month_review_build.py -q
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.modules.commcalc import month_review_build as mb

NOW = datetime(2026, 12, 7, 18, 0, 0, tzinfo=timezone.utc)
MONTHS = ["2026-09", "2026-10", "2026-11", "2026-12"]
ORG = "00000000-0000-0000-0000-000000000001"


def _iso(dt):
    return dt.isoformat()


class TestWhichDocumentIsBeingAskedFor:
    def _key(self, **over):
        base = dict(org_id=ORG, months=MONTHS, markets=["Queens"], stores=[],
                    carrier="boost", with_pl=True)
        return mb.job_key(**{**base, **over})

    def test_the_same_ask_is_the_same_job(self):
        assert self._key() == self._key()

    def test_a_key_is_short_enough_to_live_in_a_url(self):
        assert 8 <= len(self._key()) <= 64 and self._key().isalnum()

    @pytest.mark.parametrize("field,value", [
        ("months", ["2026-08", "2026-09", "2026-10", "2026-11"]),
        ("markets", ["Brooklyn"]),
        ("stores", ["B-1598"]),
        ("carrier", "verizon"),
        ("with_pl", False),
    ])
    def test_every_part_of_the_ask_changes_the_job(self, field, value):
        """A part of the ask that did not reach the key would serve one caller another's document."""
        assert self._key() != self._key(**{field: value})

    def test_THE_SCOPE_IS_PART_OF_THE_KEY(self):
        """THE SECURITY PROPERTY. A stored pack is a scoped document at rest: a manager bounded to
        Queens and one bounded to Brooklyn ask for the same window and must not meet."""
        assert self._key(markets=["Queens"]) != self._key(markets=["Brooklyn"])
        assert self._key(markets=[]) != self._key(markets=["Queens"])

    def test_another_tenant_asking_for_the_same_thing_is_a_different_job(self):
        assert self._key() != self._key(org_id="00000000-0000-0000-0000-0000000000b2")

    def test_the_order_a_caller_happened_to_type_them_in_does_not_matter(self):
        """Otherwise the same document would be built twice and paid for twice."""
        assert (mb.job_key(org_id=ORG, months=MONTHS, markets=["A", "B"], stores=["s2", "s1"],
                           carrier="boost", with_pl=True)
                == mb.job_key(org_id=ORG, months=list(reversed(MONTHS)), markets=["B", "A"],
                              stores=["s1", "s2"], carrier="boost", with_pl=True))

    def test_case_and_whitespace_in_a_market_name_do_not_split_a_job(self):
        """`storeops.stores.market` and `commcalc.store_mapping.market` are known to differ in
        spelling (§COMMCALC-103.4), and a key that split on that would build the same pack twice."""
        assert (mb.job_key(org_id=ORG, months=MONTHS, markets=[" new  york "], stores=[],
                           carrier="", with_pl=True)
                == mb.job_key(org_id=ORG, months=MONTHS, markets=["New York"], stores=[],
                              carrier="", with_pl=True))


class TestWhoMayBuildIt:
    def _row(self, **over):
        return {"status": "queued", "requested_at": _iso(NOW - timedelta(seconds=5)),
                "claimed_at": None, **over}

    def test_a_queued_row_is_claimable(self):
        assert mb.claimable(self._row(), now=NOW) is True

    def test_a_row_being_built_right_now_is_not(self):
        """Exactly one process may build a job — otherwise a 30-store tenant pays for it twice and
        two statements land on the two workers at once."""
        row = self._row(status="building", claimed_at=_iso(NOW - timedelta(seconds=30)))
        assert mb.claimable(row, now=NOW) is False

    def test_a_build_that_DIED_becomes_claimable_again(self):
        """A worker restarted mid-build leaves `building` behind for ever. Without this the person
        who pressed Download waits for a document nobody is making."""
        row = self._row(status="building",
                        claimed_at=_iso(NOW - timedelta(seconds=mb.STALE_CLAIM_S + 1)))
        assert mb.claimable(row, now=NOW) is True

    def test_the_stale_window_is_longer_than_a_real_build(self):
        """Measured: 267s for the four-month pack on the slowest tenant. A window shorter than that
        would reclaim a job that was still being built and pay for it twice."""
        assert mb.STALE_CLAIM_S > 267

    @pytest.mark.parametrize("status", ["ready", "failed"])
    def test_a_finished_row_is_not_rebuilt(self, status):
        assert mb.claimable(self._row(status=status), now=NOW) is False

    def test_a_row_claimed_with_no_timestamp_is_treated_as_stale_not_as_running(self):
        """A missing `claimed_at` on a `building` row is a bug somewhere; treating it as RUNNING
        would wedge the queue for ever, so it is treated as stale and rebuilt."""
        assert mb.claimable(self._row(status="building", claimed_at=None), now=NOW) is True

    @pytest.mark.parametrize("row", [None, {}, {"status": None}])
    def test_junk_is_not_claimable_and_nothing_raises(self, row):
        assert mb.claimable(row, now=NOW) is False


class TestWhatThePersonPressingDownloadIsTold:
    def test_a_queued_job_says_it_is_waiting_to_start(self):
        v = mb.view({"status": "queued", "requested_at": _iso(NOW)}, now=NOW)
        assert v["state"] == "queued" and v["ready"] is False
        assert v["sentence"] and "prepar" in v["sentence"].lower()

    def test_a_building_job_says_how_long_it_has_been_going(self):
        v = mb.view({"status": "building", "requested_at": _iso(NOW - timedelta(seconds=90)),
                     "claimed_at": _iso(NOW - timedelta(seconds=60))}, now=NOW)
        assert v["state"] == "building" and v["ready"] is False
        assert v["waited_s"] == 90

    def test_a_ready_job_says_so_and_when_it_was_built(self):
        v = mb.view({"status": "ready", "requested_at": _iso(NOW - timedelta(seconds=200)),
                     "built_at": _iso(NOW - timedelta(seconds=10)), "build_seconds": 190,
                     "pack": {"stores": []}}, now=NOW)
        assert v["state"] == "ready" and v["ready"] is True
        assert "ready" in v["sentence"].lower()

    def test_a_failed_job_carries_the_REASON_and_does_not_pretend_to_be_coming(self):
        """A download that waits for ever on a job that already failed is the worst of both."""
        v = mb.view({"status": "failed", "requested_at": _iso(NOW),
                     "error": "the statement could not be read"}, now=NOW)
        assert v["state"] == "failed" and v["ready"] is False
        assert "statement could not be read" in v["sentence"]

    def test_NO_ROW_is_not_a_failure_and_not_a_ready_pack(self):
        """Nobody has asked yet. A screen must be able to tell that from a build that broke."""
        v = mb.view(None, now=NOW)
        assert v["state"] == "none" and v["ready"] is False

    def test_a_ready_row_whose_pack_is_missing_is_NOT_ready(self):
        """The one state that would hand a renderer nothing and call it a document."""
        v = mb.view({"status": "ready", "built_at": _iso(NOW), "pack": None}, now=NOW)
        assert v["ready"] is False
        assert v["state"] == "failed"

    def test_an_unknown_status_is_not_invented_into_a_fourth_state(self):
        v = mb.view({"status": "whatever"}, now=NOW)
        assert v["ready"] is False and v["state"] == "failed"

    def test_every_view_carries_a_sentence_a_person_can_read(self):
        for row in (None, {"status": "queued"}, {"status": "building"},
                    {"status": "ready", "pack": {}}, {"status": "failed"}):
            v = mb.view(row, now=NOW)
            assert isinstance(v["sentence"], str) and len(v["sentence"]) > 10


class TestWhenAFinishedPackMayStillBeUsed:
    def _ready(self, built_ago_s, months=None):
        return {"status": "ready", "built_at": _iso(NOW - timedelta(seconds=built_ago_s)),
                "months": months or MONTHS, "pack": {"stores": []}}

    def test_a_pack_built_moments_ago_serves_the_download(self):
        assert mb.is_fresh(self._ready(30), months=MONTHS, now=NOW) is True

    def test_a_pack_for_a_DIFFERENT_window_is_never_served(self):
        """The window is in the key as well; this is the belt to that braces, because serving the
        wrong four months is the one failure a reader cannot detect from the document."""
        assert mb.is_fresh(self._ready(30, months=["2026-05"]), months=MONTHS, now=NOW) is False

    def test_a_pack_older_than_its_life_is_stale_so_a_new_download_rebuilds(self):
        """Figures change under it: an upload lands, a statement is corrected. A document presented
        as today's must not be last week's."""
        assert mb.is_fresh(self._ready(mb.FRESH_FOR_S + 60), months=MONTHS, now=NOW) is False

    def test_the_life_is_long_enough_to_be_worth_storing_and_short_enough_to_be_today(self):
        assert 600 <= mb.FRESH_FOR_S <= 86400

    @pytest.mark.parametrize("row", [None, {}, {"status": "queued"},
                                     {"status": "ready", "pack": None}])
    def test_anything_unfinished_is_not_fresh(self, row):
        assert mb.is_fresh(row, months=MONTHS, now=NOW) is False


class TestTheQueueDoesNotStarveItsTail:
    def test_the_oldest_unfinished_request_is_taken_first(self):
        rows = [{"status": "queued", "requested_at": _iso(NOW - timedelta(seconds=s)),
                 "job_key": f"k{s}"} for s in (10, 300, 60)]
        assert [r["job_key"] for r in mb.build_order(rows, now=NOW)] == ["k300", "k60", "k10"]

    def test_and_rows_nobody_may_build_are_left_out(self):
        rows = [{"status": "ready", "job_key": "done", "requested_at": _iso(NOW)},
                {"status": "queued", "job_key": "next", "requested_at": _iso(NOW)}]
        assert [r["job_key"] for r in mb.build_order(rows, now=NOW)] == ["next"]

    @pytest.mark.parametrize("rows", [None, [], [None, {}]])
    def test_nothing_to_do_is_an_empty_list_not_an_exception(self, rows):
        assert mb.build_order(rows, now=NOW) == []


class TestWhetherTheQueueIsThereAtAll:
    """`available()` is the only reason the I/O half of this module appears in a DB-free test: the
    SURFACES have to tell "nobody has asked for this yet" from "the background build is not
    switched on for this company yet", and `read_job` answers None to both so that a database
    without migration 1152 degrades instead of 500ing."""

    class _Client:
        def __init__(self, boom):
            self._boom = boom

        def schema(self, _name):
            return self

        def table(self, _name):
            if self._boom:
                raise RuntimeError('relation "commcalc.month_review_pack_run" does not exist')
            return self

        def select(self, *_a, **_k):
            return self

        def limit(self, _n):
            return self

        def execute(self):
            return type("R", (), {"data": []})()

    def test_a_reachable_queue_answers_yes(self):
        assert mb.available(self._Client(boom=False)) is True

    def test_a_missing_relation_answers_no_and_does_not_raise(self):
        assert mb.available(self._Client(boom=True)) is False
