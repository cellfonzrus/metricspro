"""A WEDGED DATABASE MUST NOT HOLD THE PLATFORM'S CONNECTIONS — §CORE-74.7, with a real server.

The unit tests prove the decisions and the stamp. These drive the REAL `httpx` client the app
injects into postgrest, against a REAL HTTP server that is deliberately slow, through the REAL
FastAPI exception chain — the three places the 2026-12-09 outage actually happened.

Every test here sets `SUPABASE_HTTP_TIMEOUT=1` so the suite does not sit for 24 seconds proving a
mechanism. The declared 24s itself is asserted in the unit tests and pinned in
`harness_db_resilience.py` §G; what is proved here is that the budget REACHES the socket, that a
declared background job is not cut short by it, and that the user gets an honest 503.
"""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import db_resilience as dbr


class _SlowHandler(BaseHTTPRequestHandler):
    delay_s = 30.0
    protocol_version = "HTTP/1.1"

    def _answer(self):
        time.sleep(self.delay_s)
        body = b'[{"id": 1}]'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = _answer
    do_POST = _answer

    def log_message(self, *a):   # keep the test output readable
        pass


@pytest.fixture
def slow_db():
    """A stand-in database that takes `delay_s` to answer anything."""
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _SlowHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


@pytest.fixture(autouse=True)
def one_second_budget(monkeypatch):
    monkeypatch.setenv("SUPABASE_HTTP_TIMEOUT", "1")
    dbr.reset_pool_stats()


def _client(base):
    return dbr.build_pool_client(base)


class TestTheConnectionComesBack:
    def test_a_read_gives_up_on_its_budget_and_not_on_the_worker_timeout(self, slow_db):
        c = _client(slow_db)
        started = time.monotonic()
        with pytest.raises(dbr.DatabaseUnavailable) as e:
            c.get("/rest/v1/raw_mi")
        spent = time.monotonic() - started
        # The point of the whole change: it ended in about a second, not in two minutes.
        assert spent < 10, f"waited {spent:.1f}s"
        assert e.value.status_code == 503
        assert "did not answer" in e.value.detail and "1 seconds" in e.value.detail
        c.close()

    def test_it_is_counted_once_and_never_replayed(self, slow_db):
        c = _client(slow_db)
        with pytest.raises(dbr.DatabaseUnavailable):
            c.get("/rest/v1/raw_mi")
        stats = dbr.pool_stats()
        assert stats["timed_out"] == 1
        assert stats["read_retried"] == 0, "a timeout must not double the load on a starved pool"
        c.close()

    def test_a_write_that_timed_out_says_its_outcome_is_unknown(self, slow_db):
        c = _client(slow_db)
        with pytest.raises(dbr.DatabaseUnavailable) as e:
            c.post("/rest/v1/daily_closing", json={"store": "X"})
        assert "may already have been applied" in e.value.detail
        c.close()

    def test_a_declared_background_job_is_NOT_cut_short_by_the_interactive_budget(self, slow_db):
        # The discriminating test. The interactive budget is 1s here and the server answers after
        # 3s, so an ordinary read fails and the declared poller tick succeeds — on the same client,
        # the same socket pool, the same second.
        _SlowHandler.delay_s = 3.0
        try:
            c = _client(slow_db)
            with pytest.raises(dbr.DatabaseUnavailable):
                c.get("/rest/v1/month_review_pack_run")
            with dbr.long_running("month-review build poller tick"):
                r = c.get("/rest/v1/month_review_pack_run")
            assert r.status_code == 200 and r.json() == [{"id": 1}]
            c.close()
        finally:
            _SlowHandler.delay_s = 30.0

    def test_a_healthy_read_is_untouched(self, slow_db):
        _SlowHandler.delay_s = 0.0
        try:
            c = _client(slow_db)
            r = c.get("/rest/v1/stores")
            assert r.status_code == 200 and r.json() == [{"id": 1}]
            assert dbr.pool_stats()["timed_out"] == 0
            c.close()
        finally:
            _SlowHandler.delay_s = 30.0


class TestWhatTheScreenSees:
    def test_the_till_gets_a_503_it_can_act_on_instead_of_a_blank_screen(self, slow_db):
        # Before this change the worker was killed at 120s and the screen fell through to its own
        # empty state, which reads as "you have sold nothing" rather than "the database is slow".
        app = FastAPI()
        client = _client(slow_db)

        @app.post("/closing/submit")
        def submit():
            client.post("/rest/v1/daily_closing", json={"store": "X"})
            return {"ok": True}

        tc = TestClient(app, raise_server_exceptions=False)
        r = tc.post("/closing/submit")
        assert r.status_code == 503, r.text[:300]
        detail = (r.json() or {}).get("detail", "")
        assert "did not answer" in detail
        assert "system error occurred" not in detail
        assert r.headers.get("retry-after") == "1"
        client.close()

    def test_postgrest_itself_surfaces_the_503_rather_than_masking_it(self, slow_db):
        # The app never calls httpx directly: every read goes through postgrest's `.execute()`.
        from postgrest import SyncPostgrestClient
        client = _client(slow_db)
        pg = SyncPostgrestClient(f"{slow_db}/rest/v1", schema="commcalc", http_client=client)
        with pytest.raises(dbr.DatabaseUnavailable):
            pg.from_("raw_mi").select("id").limit(1).execute()
        pg.session.close()


class TestItDidNotLoosenAnything:
    def test_the_background_budget_ignores_the_interactive_escape_hatch(self):
        from app.core import capacity as cap
        assert dbr.round_trip_timeout("background") == float(cap.WORKER_TIMEOUT_S)

    def test_an_undeclared_kind_cannot_reach_a_socket_at_all(self, slow_db):
        from app.core import capacity as cap
        with pytest.raises(ValueError):
            cap.round_trip_timeout_s("report")
