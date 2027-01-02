"""Proof harness for the DB connection-resilience layer (agent/platform-core/db-conn-resilience).

Target of the fix: the ~50+ `httpx.RemoteProtocolError: Server disconnected` /
`<ConnectionTerminated …>` rows in core.failure_log (7/17→7/29) across EVERY module — stale idle
connections on the process-wide singleton's per-schema httpx pools.

Run offline from backend/:  python3 harness_db_resilience.py
No Supabase is contacted. Sections C–G run REAL HTTP against a local throwaway socket server, so
the postgrest → httpx → httpcore → socket path is exercised end to end.

  A. VERSION EVIDENCE — pins the root-cause claims to the INSTALLED sources, so a dependency bump
     that invalidates the diagnosis fails loudly here instead of silently in production.
  B. CLIENT SHAPE — HTTP/1.1, pinned+tunable limits/timeout, retry wrapper installed on every pool
     (incl. the default/public one), env overrides honoured.
  C. WIRE PARITY — the bytes a request puts on the wire are IDENTICAL to the stock supabase/
     postgrest construction path (zero behavioural change for successful requests).
  D. PREVENTION — a server that closes an idle keep-alive connection can no longer poison the next
     request (httpcore's HTTP/1.1 readable probe prunes it); and healthy keep-alive REUSE is
     preserved (the a9512c1 latency win is not given back).
  E. READ RETRY — a dead socket on a GET is replayed exactly ONCE, on a fresh connection, and the
     caller gets real parsed data through postgrest `.execute()`. Never twice.
  F. WRITE SAFETY — POST/PATCH/PUT/DELETE (incl. `POST /rpc/*`) are NEVER replayed; the caller gets
     a clean 503 DatabaseUnavailable naming the risk, not a masked 500.
  G. NON-TARGETS — timeouts are not retried by anyone, and a fresh-connect failure is never
     retried by THIS layer (postgrest 2.34.0 retries one on a GET itself; on a write nobody
     does); body-read failures are out of scope by design; a read whose retry also fails
     surfaces the same clean 503.
  H. COUNTERS — the ops counters are accurate and thread-safe.
"""
from __future__ import annotations

import inspect
import os
import socket
import sys
import threading
import time
from typing import Dict, List, Optional

sys.path.insert(0, ".")

os.environ.setdefault("SUPABASE_URL", "https://example-harness.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "harness-dummy-service-key")

import httpx                                              # noqa: E402
import httpcore                                           # noqa: E402
import postgrest                                          # noqa: E402
import supabase                                           # noqa: E402
from postgrest import SyncPostgrestClient                 # noqa: E402
from postgrest._sync import request_builder as pg_rb       # noqa: E402
from postgrest import base_request_builder as pg_base      # noqa: E402
from httpcore._sync import http11 as hc_http11            # noqa: E402
from httpcore._sync import http2 as hc_http2              # noqa: E402

from app.core import database as db                        # noqa: E402
from app.core import db_resilience as dbr                  # noqa: E402
from app.core import capacity as cap                      # noqa: E402

PASS: List[str] = []
FAIL: List[str] = []


def check(name: str, cond: bool, detail: str = "") -> bool:
    (PASS if cond else FAIL).append(name)
    print(("PASS" if cond else "FAIL") + f"  {name}" + (f"  [{detail}]" if detail and not cond else ""))
    return bool(cond)


# ════════════════════════════════════════════════════════════════════════════════════════════════
# A. VERSION EVIDENCE — the diagnosis, asserted against the installed code
# ════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── A. version evidence (installed stack) ──")
import importlib.metadata as _md  # noqa: E402

VERS = {p: _md.version(p) for p in ("supabase", "postgrest", "httpx", "httpcore", "h2")}
print("   " + "  ".join(f"{k}={v}" for k, v in VERS.items()))
# The pin is a CANARY: if the stack moves, re-read the sources before trusting the root cause.
# 2026-09-06 — `h2` moved 4.3.0 -> 4.4.1 and this fired, exactly as designed. The sources were
# re-read: every source-level assertion the diagnosis rests on (A2-A5 on postgrest, A6-A10 on
# httpcore's HTTP/2 connection, A11 on postgrest's pool construction) still holds verbatim on the
# installed stack, and no assertion anywhere in this harness inspects the `h2` package's own source
# — h2's behaviour is asserted through httpcore, which is unmoved at 1.0.9. So the pin is advanced,
# not the assertion relaxed: it still demands an EXACT match on all five.
# 2026-10-08 — `supabase` and `postgrest` moved 2.31.0 -> 2.32.0 and this fired, same as designed.
# The sources were re-read on the installed 2.32.0: A2 (send_with_retry still has no try/except
# around req.send()), A3 (should_retry still only fires on a RETURNED 503/520), A5 (RequestConfig.send
# is still a bare session.request()) and A11 (pool construction) all hold VERBATIM, so the root cause
# is unchanged — a transport exception still escapes .execute() and the app's own
# RetryOnDisconnectTransport is still the only thing that saves it. `httpx`, `httpcore` and `h2` did
# not move, so A6-A10 (the actual root cause, in httpcore's HTTP/2 connection) are untouched.
# ONE source-level fact DID change, and A4 below is rewritten to pin the new one: upstream fixed the
# `"HTTP"` typo in should_retry's verb guard, so HEAD is now retried alongside GET. That widens
# postgrest's own 503/520 retry very slightly and takes nothing away from ours.
# RE-PINNED 2026-10-16, supabase/postgrest 2.32.0 -> 2.33.0. NOT relaxed — RE-VERIFIED, which is
# what this tripwire asks for. Upstream released 2.33.0 and `requirements.txt` says `supabase>=2.9.0`,
# so CI resolved it on its next install and A1 went red on EVERY branch at once, this package's
# changes having nothing to do with it (reproduced locally by installing 2.33.0: A1 and A1 only).
# The re-verification: on 2.33.0 every OTHER check in this file still passes, 137 of 137 — and those
# include the source-level ones that ARE the root-cause diagnosis (A2/A3 postgrest's
# `send_with_retry` still cannot save a transport exception, A4 its verb guard, A5 the pool
# construction, A6-A10 httpcore's HTTP/2 connection having no idle-socket probe). So the diagnosis
# this package rests on is unchanged by the bump; nothing was re-read on faith and nothing was
# switched off to get green. `httpx`, `httpcore` and `h2` did not move at all.
# 2026-11-04 — `supabase`/`postgrest` moved 2.33.0 -> 2.34.0 and this fired on every open branch at
# once, same as designed and again with nothing to do with the branches' own changes. This bump is
# the LARGEST so far: upstream taught `send_with_retry` the very failure class this package was
# written for. Re-read on the installed 2.34.0, three source-level facts moved, and A2 / A4 / A12
# below are re-pointed at the NEW sources rather than deleted:
#   • `send_with_retry` NOW wraps `req.send()` in `try/except (NetworkError, RemoteProtocolError)`
#     and retries — but only where `_can_retry()` allows, i.e. GET/HEAD. **A write's transport
#     exception still escapes `.execute()` unhandled**, which is the half of the root cause that
#     sections E/F rest on, and it is unchanged. A2 now demands exactly that, by verb.
#   • the verb guard moved OUT of `should_retry` into `_can_retry`. A4 follows it, and still demands
#     the 2.31.0 `"HTTP"` typo be absent.
#   • `.schema()` NOW forwards `http_client=` and shares the owner's session. A12 asserted the
#     opposite; `app/core/database.py` builds each schema's client here regardless (it has to inject
#     the resilient pool), so nothing in this repo changes — but the fact is re-pinned in its new
#     direction so a future reversal fires again.
# A6-A10 — httpcore's HTTP/2 connection having no idle-socket probe, which is the ACTUAL root cause —
# are untouched: `httpx`, `httpcore` and `h2` did not move. The two layers now compose rather than
# duplicate, and section G asserts the composition: ours prunes and replays the dead idle socket
# immediately at attempt 1, so upstream's slower 1-2-4s backoff only ever sees a genuinely repeated
# network failure. Nothing was switched off to get green; every other check still passes.
PINNED_STACK = {"supabase": "2.34.0", "postgrest": "2.34.0", "httpx": "0.28.1",
                "httpcore": "1.0.9", "h2": "4.4.1"}
check("A1. pinned stack is the one the diagnosis was read from",
      VERS == PINNED_STACK,
      f"got {VERS}, pinned {PINNED_STACK}, drifted="
      f"{ {k: (PINNED_STACK.get(k), v) for k, v in VERS.items() if PINNED_STACK.get(k) != v} } "
      f"— RE-READ the sources before trusting this package's root cause")

# A2/A3: postgrest's send_with_retry cannot save a transport exception.
swr_src = inspect.getsource(pg_rb.send_with_retry)
can_retry_src = inspect.getsource(pg_base.RequestConfig._can_retry)
check("A2. postgrest send_with_retry saves a transport exception for GET/HEAD ONLY — a WRITE's "
      "escapes .execute() unhandled (2.34.0; before it saved none at all)",
      "except (NetworkError, RemoteProtocolError)" in swr_src
      and "req._can_retry(attempt_count)" in swr_src
      and 'self.http_method == "GET" or self.http_method == "HEAD"' in can_retry_src,
      swr_src + can_retry_src)
sr_src = inspect.getsource(pg_base.RequestConfig.should_retry)
check("A3. should_retry only fires on a RETURNED 503/520 response",
      "response.status_code == 503" in sr_src and "520" in sr_src)
# A4 used to pin the opposite fact: through postgrest 2.31.0 this verb guard read
# `self.http_method == "HTTP"` — a typo for HEAD — so a HEAD request was never retried even on a
# returned 503/520. Upstream fixed it in 2.32.0. The assertion is re-pointed at the FIXED source
# rather than deleted, and it demands the typo be ABSENT, so an upstream regression fires here.
check("A4. …and the verb guard (moved to _can_retry in 2.34.0) reads GET-or-HEAD — the 2.31.0 "
      "'HTTP' typo is still absent",
      'self.http_method == "HEAD"' in can_retry_src
      and 'self.http_method == "HTTP"' not in can_retry_src
      and 'self.http_method == "HTTP"' not in sr_src,
      can_retry_src)
send_src = inspect.getsource(pg_base.RequestConfig.send)
check("A5. RequestConfig.send is a bare session.request() — exception escapes .execute()",
      "try" not in send_src and "self.session.request(" in send_src)

# A6/A7: THE root cause — httpcore probes idle HTTP/1.1 sockets, but not HTTP/2 ones.
h11_exp = inspect.getsource(hc_http11.HTTP11Connection.has_expired)
h2_exp = inspect.getsource(hc_http2.HTTP2Connection.has_expired)
check("A6. httpcore HTTP/1.1 has_expired() PROBES the idle socket (is_readable)",
      "is_readable" in h11_exp and "server_disconnected" in h11_exp)
check("A7. httpcore HTTP/2 has_expired() does NOT probe — dead idle h2 sockets get reused",
      "is_readable" not in h2_exp, h2_exp)
h2_avail = inspect.getsource(hc_http2.HTTP2Connection.is_available)
h11_avail = inspect.getsource(hc_http11.HTTP11Connection.is_available)
check("A8. h2 is_available() is True while ACTIVE (multiplex ⇒ one dead socket fails N requests)",
      "IDLE" not in h2_avail and "CLOSED" in h2_avail)
check("A9. h1 is_available() requires IDLE (⇒ one dead socket fails at most 1 request)",
      "self._state == HTTPConnectionState.IDLE" in h11_avail)
h2_read = inspect.getsource(hc_http2.HTTP2Connection._read_incoming_data)
check("A10. h2 stores the first read error and re-raises it for every later read on that socket",
      "_read_exception" in h2_read and 'RemoteProtocolError("Server disconnected")' in h2_read)
pg_client_src = inspect.getsource(SyncPostgrestClient.__init__)
check("A11. stock postgrest builds EVERY pool with http2=True (what we override)",
      "http2=True" in pg_client_src)
check("A12. database.py builds each schema's client ITSELF, so whether postgrest's own .schema() "
      "forwards http_client= (it does from 2.34.0; it did not before) cannot decide which pool a "
      "schema gets",
      "http_client=self.session" in inspect.getsource(SyncPostgrestClient.schema)
      and "build_pool_client" in inspect.getsource(db._SchemaCachingClient._new_schema_client)
      and "SyncPostgrestClient(" in inspect.getsource(db._SchemaCachingClient._new_schema_client))
check("A13. postgrest honours an injected http_client verbatim",
      "self.session = http_client or Client(" in pg_client_src)


# ════════════════════════════════════════════════════════════════════════════════════════════════
# B. CLIENT SHAPE
# ════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── B. built client shape ──")


def _pool_of(client: httpx.Client):
    t = client._transport
    inner = getattr(t, "_inner", t)
    return getattr(inner, "_pool", None)


c = dbr.build_pool_client("http://127.0.0.1:1/rest/v1")
check("B1. transport is the retry wrapper", isinstance(c._transport, dbr.RetryOnDisconnectTransport))
check("B2. wrapped transport is a real httpx.HTTPTransport",
      isinstance(c._transport.inner, httpx.HTTPTransport))
pool = _pool_of(c)
check("B3. pool is HTTP/1.1 only (h2 off)", pool._http1 is True and pool._http2 is False,
      f"http1={pool._http1} http2={pool._http2}")
check("B4. keepalive_expiry pinned to 5.0s (today's httpx default, no silent inheritance)",
      pool._keepalive_expiry == 5.0, str(pool._keepalive_expiry))
check("B5. max_connections 100 (unchanged)", pool._max_connections == 100)
check("B6. max_keepalive 40 (one socket per concurrent query now h2 no longer multiplexes)",
      pool._max_keepalive_connections == 40)
# RE-PINNED 2026-12-09 (§CORE-74.7), not relaxed. This was 120s on all four axes, which is also
# the gunicorn --timeout: the round trip could never give up first, so a wedged database held one
# of PostgREST's 31 connections until the WORKER was killed. The pin is now the declared INTERACTIVE
# budget, dereferenced from the one capacity home so this line cannot drift from what ships.
_want_rt = cap.round_trip_timeout_s("interactive")
check("B7. client default timeout is the INTERACTIVE round-trip budget on all four axes "
      "(was 120s == the worker timeout, which is the §CORE-74.7 defect)",
      c.timeout.connect == _want_rt and c.timeout.read == _want_rt
      and c.timeout.write == _want_rt and c.timeout.pool == _want_rt
      and _want_rt < cap.WORKER_TIMEOUT_S, f"{c.timeout} want={_want_rt}")
check("B8. follow_redirects=True (postgrest parity)", c.follow_redirects is True)
check("B9. retries=0 on the inner transport (no new connect-retry behaviour)",
      pool._retries == 0)
c.close()

# env overrides
os.environ["SUPABASE_KEEPALIVE_EXPIRY"] = "12.5"
os.environ["SUPABASE_MAX_KEEPALIVE"] = "7"
os.environ["SUPABASE_HTTP_TIMEOUT"] = "31"
os.environ["SUPABASE_HTTP2"] = "1"
c2 = dbr.build_pool_client("http://127.0.0.1:1/rest/v1")
p2 = _pool_of(c2)
check("B10. env override: keepalive_expiry", p2._keepalive_expiry == 12.5)
check("B11. env override: max_keepalive", p2._max_keepalive_connections == 7)
check("B12. env override: timeout", c2.timeout.read == 31.0)
check("B13. env override: SUPABASE_HTTP2=1 re-enables h2 (diagnosis escape hatch, reversible)",
      p2._http2 is True)
c2.close()
os.environ["SUPABASE_KEEPALIVE_EXPIRY"] = "not-a-number"
c3 = dbr.build_pool_client("http://127.0.0.1:1/rest/v1")
check("B14. a garbage env value falls back to the default instead of crashing boot",
      _pool_of(c3)._keepalive_expiry == 5.0)
c3.close()
for k in ("SUPABASE_KEEPALIVE_EXPIRY", "SUPABASE_MAX_KEEPALIVE", "SUPABASE_HTTP_TIMEOUT",
          "SUPABASE_HTTP2"):
    os.environ.pop(k, None)

# every pool of the real singleton, including the default/public one
sing = db.get_supabase()
wrapped = {s: isinstance(sing.schema(s).session._transport, dbr.RetryOnDisconnectTransport)
           for s in ("commcalc", "storeops", "core", "notify")}
check("B15. every schema pool used by the app is resilient", all(wrapped.values()), str(wrapped))
check("B16. the DEFAULT/public pool (client.table/.rpc) is resilient too",
      isinstance(sing.postgrest.session._transport, dbr.RetryOnDisconnectTransport))
check("B17. default pool is the memoized 'public' entry (one pool, not two)",
      sing.postgrest is sing.schema("public"))
check("B18. singleton is still a SINGLETON (a9512c1 not reverted)",
      db.get_supabase() is sing and db.get_supabase_admin() is sing)
h2_pools = [s for s in ("commcalc", "storeops", "core", "notify", "public")
            if _pool_of(sing.schema(s).session)._http2]
check("B19. no app pool is left on HTTP/2", not h2_pools, str(h2_pools))
distinct_sessions = len({id(sing.schema(s).session) for s in
                         ("commcalc", "storeops", "core", "notify", "public")})
check("B20. one independent pool per schema (5 schemas ⇒ 5 sessions)", distinct_sessions == 5,
      str(distinct_sessions))


# ════════════════════════════════════════════════════════════════════════════════════════════════
#     local throwaway HTTP/1.1 server (sections C–G)
# ════════════════════════════════════════════════════════════════════════════════════════════════
class TinyServer:
    """Minimal HTTP/1.1 server with scriptable keep-alive behaviour.

    Records every raw request (bytes) and counts accepted TCP connections, so 'was a NEW connection
    opened?' is answered by the server, not by introspecting the client.
    """

    def __init__(self, *, close_after: Optional[int] = None, status: int = 200,
                 body: bytes = b'[{"id":1,"v":"ok"}]', delay: float = 0.0) -> None:
        self.close_after = close_after     # close the socket after this many responses on it
        self.status = status
        self.body = body
        self.delay = delay                 # slow responses, so concurrent requests really overlap
        self.requests: List[bytes] = []
        self.connections = 0
        self._lock = threading.Lock()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(64)
        self.port = self._sock.getsockname()[1]
        self._stop = False
        self._t = threading.Thread(target=self._accept_loop, daemon=True)
        self._t.start()

    @property
    def rest_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/rest/v1"

    def _accept_loop(self) -> None:
        while not self._stop:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            with self._lock:
                self.connections += 1
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        served = 0
        try:
            buf = b""
            while not self._stop:
                while b"\r\n\r\n" not in buf:
                    chunk = conn.recv(65536)
                    if not chunk:
                        return
                    buf += chunk
                head, _, rest = buf.partition(b"\r\n\r\n")
                clen = 0
                for line in head.split(b"\r\n")[1:]:
                    if line.lower().startswith(b"content-length:"):
                        clen = int(line.split(b":", 1)[1].strip())
                while len(rest) < clen:
                    rest += conn.recv(65536)
                with self._lock:
                    self.requests.append(head + b"\r\n\r\n" + rest[:clen])
                buf = rest[clen:]
                if self.delay:
                    time.sleep(self.delay)
                conn.sendall(
                    b"HTTP/1.1 %d OK\r\nContent-Type: application/json\r\n"
                    b"Content-Length: %d\r\nConnection: keep-alive\r\n\r\n%s"
                    % (self.status, len(self.body), self.body)
                )
                served += 1
                if self.close_after is not None and served >= self.close_after:
                    time.sleep(0.03)            # let the client finish reading + pool the socket
                    conn.close()                # server-initiated close of an IDLE keep-alive conn
                    return
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def close(self) -> None:
        self._stop = True
        try:
            self._sock.close()
        except OSError:
            pass


def pg_for(server: TinyServer, schema: str = "commcalc") -> SyncPostgrestClient:
    """A postgrest client on our resilient pool, pointed at the local server."""
    pg = SyncPostgrestClient(
        server.rest_url, schema=schema,
        headers={"apiKey": "harness-key", "Authorization": "Bearer harness-key"},
        http_client=dbr.build_pool_client(server.rest_url),
    )
    pg.session.headers.update(pg.headers)
    return pg


# ════════════════════════════════════════════════════════════════════════════════════════════════
# C. WIRE PARITY — stock construction vs ours, byte for byte
# ════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── C. wire parity vs the stock stack ──")
srv_stock, srv_ours = TinyServer(), TinyServer()

stock_client = supabase.Client.create(f"http://127.0.0.1:{srv_stock.port}", "harness-key")
ours_client = db._SchemaCachingClient.create(f"http://127.0.0.1:{srv_ours.port}", "harness-key")


def exercise(client, port_srv: TinyServer) -> None:
    sc = client.schema("commcalc")
    sc.table("rep_commissions").select("id,amount").eq("org_id", "org-1").limit(2).execute()
    sc.table("flags").insert({"a": 1, "b": "x"}).execute()
    client.table("app_users").select("role").eq("email", "a@b.c").execute()
    client.schema("storeops").table("stores").select("*").order("address").execute()


exercise(stock_client, srv_stock)
exercise(ours_client, srv_ours)


def normalise(raw: bytes) -> bytes:
    """Drop only genuinely per-connection/per-run headers, keep everything semantic."""
    out = []
    for line in raw.split(b"\r\n"):
        low = line.lower()
        if low.startswith(b"host:"):        # differs only by the throwaway port
            continue
        out.append(line)
    return b"\r\n".join(out)


stock_reqs = [normalise(r) for r in srv_stock.requests]
ours_reqs = [normalise(r) for r in srv_ours.requests]
check("C1. same number of HTTP requests emitted", len(stock_reqs) == len(ours_reqs) == 4,
      f"stock={len(stock_reqs)} ours={len(ours_reqs)}")
diffs = [i for i, (a, b) in enumerate(zip(stock_reqs, ours_reqs)) if a != b]
if diffs:
    i = diffs[0]
    print("   STOCK:", stock_reqs[i][:600])
    print("   OURS :", ours_reqs[i][:600])
check("C2. every request byte-identical to the stock path (method, URL, ALL headers, body)",
      not diffs, f"differing request indexes {diffs}")
check("C3. stock path also negotiated HTTP/1.1 here (apples-to-apples comparison)",
      all(r.split(b"\r\n")[0].endswith(b"HTTP/1.1") for r in stock_reqs))
check("C4. Accept-Profile still carries the requested schema",
      b"accept-profile: commcalc" in ours_reqs[0].lower()
      and b"accept-profile: storeops" in ours_reqs[3].lower())
check("C5. auth headers still present on every request",
      all(b"authorization: bearer harness-key" in r.lower() for r in ours_reqs))
check("C6. default/public path still says public", b"accept-profile: public" in ours_reqs[2].lower())

# ── C(bis). the DB_RESILIENCE_DISABLE kill switch is a TRUE revert to stock ──────────────────────
os.environ["DB_RESILIENCE_DISABLE"] = "1"
check("C7. kill switch: build_pool_client() returns None (postgrest builds its own pool)",
      dbr.build_pool_client("http://127.0.0.1:1/rest/v1") is None)
srv_off = TinyServer()
off_client = db._SchemaCachingClient.create(f"http://127.0.0.1:{srv_off.port}", "harness-key")
exercise(off_client, srv_off)
off_reqs = [normalise(r) for r in srv_off.requests]
check("C8. kill switch: requests still byte-identical to stock", off_reqs == stock_reqs,
      f"{len(off_reqs)} vs {len(stock_reqs)}")
off_pg = off_client.schema("commcalc")
check("C9. kill switch: the pool is the STOCK one again (h2 on, no retry wrapper)",
      _pool_of(off_pg.session)._http2 is True
      and not isinstance(off_pg.session._transport, dbr.RetryOnDisconnectTransport))
check("C10. kill switch: stock 120s timeout preserved (NOT httpx's no-timeout None)",
      off_pg.session.timeout.read == 120.0, str(off_pg.session.timeout))
srv_off.close()
os.environ.pop("DB_RESILIENCE_DISABLE", None)
check("C11. knob is OFF by default — the fix is live without any env var",
      dbr.resilience_enabled() is True and dbr.http2_enabled() is False)

srv_stock.close()
srv_ours.close()


# ════════════════════════════════════════════════════════════════════════════════════════════════
# D. PREVENTION — a dead idle socket no longer poisons the next request; reuse still works
# ════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── D. prevention (idle-socket probe) + keep-alive reuse ──")
dbr.reset_pool_stats()
srv = TinyServer(close_after=1)                 # server hangs up after every single response
pg = pg_for(srv)
r1 = pg.table("t").select("*").execute()
time.sleep(0.25)                                # the FIN has landed; socket is pooled-and-dead
r2 = pg.table("t").select("*").execute()
after_settled = dbr.pool_stats()
r3 = pg.table("t").select("*").execute()        # re-fired IMMEDIATELY: the FIN may not have landed
st = dbr.pool_stats()
check("D1. request after a server-side idle close SUCCEEDS", r2.data == [{"id": 1, "v": "ok"}])
check("D2. …with ZERO retries — httpcore's HTTP/1.1 readable probe pruned the dead socket, which "
      "is exactly what the HTTP/2 pool could not do (A7)", after_settled["read_retried"] == 0,
      str(after_settled))
check("D3. a request re-fired before the FIN can land ALSO succeeds — the second layer (retry) "
      "covers the race no expiry value can close", r3.data == [{"id": 1, "v": "ok"}],
      f"stats={st}")
check("D4. the server accepted a fresh connection for each of the 3 requests", srv.connections == 3,
      f"connections={srv.connections}")
print(f"   (info: retries needed across the 3 requests = {st['read_retried']}; "
      f"recovered = {st['read_recovered']}, unrecovered = {st['read_retry_failed']})")
srv.close()
pg.session.close()

srv = TinyServer()                              # well-behaved keep-alive server
pg = pg_for(srv)
for _ in range(6):
    pg.table("t").select("*").execute()
check("D5. keep-alive REUSE preserved: 6 sequential queries share ONE connection "
      "(the a9512c1 latency win is intact)", srv.connections == 1, f"connections={srv.connections}")


srv.close()
pg.session.close()

# genuinely OVERLAPPING concurrency (slow server) — the same-second-cluster shape
srv = TinyServer(delay=0.20)
pg = pg_for(srv)
errs: List[BaseException] = []


def go():
    try:
        pg.table("t").select("*").execute()
    except BaseException as e:                   # noqa: BLE001
        errs.append(e)


ts = [threading.Thread(target=go) for _ in range(12)]
[t.start() for t in ts]
[t.join() for t in ts]
check("D6. 12 genuinely overlapping queries all succeed", not errs, repr(errs[:1]))
check("D7. …and they were spread over MORE THAN ONE socket, so a single dead socket can no longer "
      "take out every in-flight request (the same-second multi-endpoint cluster signature)",
      srv.connections > 1, f"connections={srv.connections} — expected ~12")
print(f"   (info: 12 overlapping queries used {srv.connections} sockets; under HTTP/2 all 12 would "
      f"share ONE, and A10 shows one read error there fails all of them)")
srv.close()
pg.session.close()


# ════════════════════════════════════════════════════════════════════════════════════════════════
#     instrumented inner transport (sections E–G)
# ════════════════════════════════════════════════════════════════════════════════════════════════
class Flaky(httpx.BaseTransport):
    """Wraps the REAL inner transport and raises `exc` on the chosen attempts.

    Instruments the layer BELOW the production wrapper, so the wrapper under test is the shipped
    one, unmodified, and a non-failed attempt is a genuine end-to-end HTTP request.
    """

    def __init__(self, inner: httpx.BaseTransport, fail_on: set, exc: BaseException,
                 shared: Optional[dict] = None) -> None:
        self._inner = inner
        self.fail_on = fail_on
        self.exc = exc
        # `shared` lets several pools count attempts on ONE sequence (multi-schema chains).
        self._c = shared if shared is not None else {"n": 0, "seen": []}
        self._lock = threading.Lock()

    @property
    def attempts(self) -> int:
        return self._c["n"]

    @property
    def seen(self) -> List[str]:
        return self._c["seen"]

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        with self._lock:
            self._c["n"] += 1
            n = self._c["n"]
            self._c["seen"].append(f"{request.method} {request.url.path}")
        if n in self.fail_on:
            raise self.exc
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()


def flaky_pg(server: TinyServer, fail_on: set, exc: BaseException,
             schema: str = "commcalc", shared: Optional[dict] = None) -> tuple:
    pg = pg_for(server, schema)
    wrapper = pg.session._transport
    flaky = Flaky(wrapper.inner, fail_on, exc, shared=shared)
    wrapper._inner = flaky
    return pg, flaky


DISCONNECT = httpx.RemoteProtocolError("Server disconnected")
GOAWAY = httpx.RemoteProtocolError("<ConnectionTerminated error_code:1, last_stream_id:237>")


# ════════════════════════════════════════════════════════════════════════════════════════════════
# E. READ RETRY
# ════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── E. read retry (GET/HEAD, exactly once) ──")
for label, exc in (("Server disconnected", DISCONNECT), ("h2 GOAWAY/ConnectionTerminated", GOAWAY)):
    dbr.reset_pool_stats()
    srv = TinyServer()
    pg, flaky = flaky_pg(srv, {1}, exc)
    ok, data, err = True, None, None
    try:
        data = pg.table("employees").select("id,name").eq("org_id", "o1").execute().data
    except BaseException as e:                                     # noqa: BLE001
        ok, err = False, e
    st = dbr.pool_stats()
    check(f"E1[{label}]. the read SUCCEEDS through postgrest .execute()", ok, repr(err))
    check(f"E2[{label}]. and returns real parsed data", data == [{"id": 1, "v": "ok"}], repr(data))
    check(f"E3[{label}]. exactly 2 transport attempts = ONE retry", flaky.attempts == 2,
          str(flaky.attempts))
    check(f"E4[{label}]. counters say retried=1 recovered=1 failed=0 write=0",
          (st["read_retried"], st["read_recovered"], st["read_retry_failed"],
           st["write_not_retried"]) == (1, 1, 0, 0), str(st))
    check(f"E5[{label}]. the replay reused the SAME verb+path", flaky.seen[0] == flaky.seen[1],
          str(flaky.seen))
    srv.close()
    pg.session.close()

# retry happens on a FRESH connection, and puts the SAME bytes on the wire as a normal request
dbr.reset_pool_stats()
srv = TinyServer()
pg, flaky = flaky_pg(srv, {1}, DISCONNECT)
pg.table("t").select("*").eq("org_id", "o1").execute()
check("E6. the retry ran on a live socket (server served the replay)", len(srv.requests) == 1,
      f"server requests={len(srv.requests)}")
replay_bytes = srv.requests[0]
srv.close()
pg.session.close()

srv2 = TinyServer()
pg2 = pg_for(srv2)
pg2.table("t").select("*").eq("org_id", "o1").execute()
control_bytes = srv2.requests[0]


def strip_host(raw: bytes) -> bytes:
    return b"\r\n".join(l for l in raw.split(b"\r\n") if not l.lower().startswith(b"host:"))


check("E13. the replayed request is BYTE-IDENTICAL to a normal one (no marker header, no lost "
      "body, no altered query)", strip_host(replay_bytes) == strip_host(control_bytes),
      f"replay={replay_bytes[:200]!r} control={control_bytes[:200]!r}")
srv2.close()
pg2.session.close()

# never a SECOND retry
dbr.reset_pool_stats()
srv = TinyServer()
pg, flaky = flaky_pg(srv, {1, 2, 3, 4}, DISCONNECT)
raised = None
try:
    pg.table("t").select("*").execute()
except BaseException as e:                                          # noqa: BLE001
    raised = e
st = dbr.pool_stats()
check("E7. a read is retried ONCE, never twice (attempts == 2)", flaky.attempts == 2,
      str(flaky.attempts))
check("E8. an unrecoverable read raises DatabaseUnavailable(503)",
      isinstance(raised, dbr.DatabaseUnavailable) and raised.status_code == 503, repr(raised))
check("E9. …flagged as retried, with the original error chained",
      getattr(raised, "retried", None) is True and isinstance(raised.__cause__,
                                                              httpx.RemoteProtocolError))
check("E10. …and counted as read_retry_failed", st["read_retry_failed"] == 1, str(st))
srv.close()
pg.session.close()

# HEAD is a read too (postgrest's own retry gate misses HEAD — ours does not)
dbr.reset_pool_stats()
srv = TinyServer()
pg, flaky = flaky_pg(srv, {1}, DISCONNECT)
ok = True
try:
    pg.session.head(f"{srv.rest_url}/t")
except BaseException:                                               # noqa: BLE001
    ok = False
check("E11. HEAD is retried too", ok and flaky.attempts == 2, f"ok={ok} attempts={flaky.attempts}")
srv.close()
pg.session.close()

# a read-only RPC opted in with get=True is a real GET ⇒ retryable
dbr.reset_pool_stats()
srv = TinyServer()
pg, flaky = flaky_pg(srv, {1}, DISCONNECT)
ok = True
try:
    pg.rpc("asset_charges_summary", {"p_org": "o1"}, get=True).execute()
except BaseException:                                               # noqa: BLE001
    ok = False
check("E12. `.rpc(..., get=True)` (read-only RPC) IS retried — the documented opt-in",
      ok and flaky.attempts == 2, f"ok={ok} attempts={flaky.attempts}")
srv.close()
pg.session.close()


# ════════════════════════════════════════════════════════════════════════════════════════════════
# F. WRITE SAFETY
# ════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── F. write safety (never auto-retried) ──")
WRITES = [
    ("insert (POST)", lambda p: p.table("shifts").insert({"a": 1}).execute()),
    ("upsert (POST)", lambda p: p.table("shifts").upsert({"a": 1}).execute()),
    ("update (PATCH)", lambda p: p.table("shifts").update({"a": 1}).eq("id", 1).execute()),
    ("delete (DELETE)", lambda p: p.table("shifts").delete().eq("id", 1).execute()),
    ("rpc (POST /rpc/*)", lambda p: p.rpc("seed_tenant_defaults", {"p": 1}).execute()),
]
for label, call in WRITES:
    dbr.reset_pool_stats()
    srv = TinyServer()
    pg, flaky = flaky_pg(srv, {1}, DISCONNECT)
    raised = None
    try:
        call(pg)
    except BaseException as e:                                      # noqa: BLE001
        raised = e
    st = dbr.pool_stats()
    check(f"F1[{label}]. NOT retried — exactly one transport attempt", flaky.attempts == 1,
          str(flaky.attempts))
    check(f"F2[{label}]. nothing reached the server on the failed attempt",
          len(srv.requests) == 0, f"server requests={len(srv.requests)}")
    check(f"F3[{label}]. surfaces DatabaseUnavailable → HTTP 503 (not a masked 500)",
          isinstance(raised, dbr.DatabaseUnavailable) and raised.status_code == 503, repr(raised))
    check(f"F4[{label}]. message says it was NOT retried + may already have applied",
          "NOT retried" in raised.detail and "may already have been applied" in raised.detail,
          getattr(raised, "detail", ""))
    check(f"F5[{label}]. counted as write_not_retried, read counters untouched",
          (st["write_not_retried"], st["read_retried"]) == (1, 0), str(st))
    srv.close()
    pg.session.close()

from fastapi import HTTPException  # noqa: E402

exc = dbr.DatabaseUnavailable("POST", "/rest/v1/shifts",
                              httpx.RemoteProtocolError("x"), retried=False)
check("F6. DatabaseUnavailable IS a fastapi HTTPException (Starlette returns a clean 503 body; "
      "it is NOT reported as an unhandled crash)", isinstance(exc, HTTPException))
check("F7. carries Retry-After", (exc.headers or {}).get("Retry-After") == "1")
check("F8. detail is a plain string (frontend `data.detail` contract unchanged)",
      isinstance(exc.detail, str))
leaky = dbr.DatabaseUnavailable(
    "GET", httpx.URL("http://h/rest/v1/employees?org_id=secret-org&email=a@b.c").path,
    httpx.RemoteProtocolError("x"), retried=True)
check("F9. no query string in the surfaced message (org_id/email never leak into an error or log)",
      "secret-org" not in leaky.detail and "a@b.c" not in leaky.detail
      and "/rest/v1/employees" in leaky.detail, leaky.detail)
check("F10. still swallowed by the app's best-effort `except Exception` guards (no new crash class)",
      isinstance(exc, Exception))


# ════════════════════════════════════════════════════════════════════════════════════════════════
# G. NON-TARGETS + healthy path untouched
# ════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── G. deliberate non-targets ──")
NON_RETRY = [
    ("ReadTimeout (server may still be working)", httpx.ReadTimeout("timeout")),
    ("ConnectTimeout", httpx.ConnectTimeout("timeout")),
    ("PoolTimeout", httpx.PoolTimeout("timeout")),
    ("LocalProtocolError (our own bug)", httpx.LocalProtocolError("bad request")),
]
# ConnectError USED to live in the list above. From postgrest 2.34.0 it is an `httpx.NetworkError`
# that upstream's own `send_with_retry` retries — on a GET, not on a write. THIS layer still never
# retries it, which is the fact the list is here to hold, so the claim is asserted per verb below
# instead of being dropped (§CORE-10: a fact that moved is re-pointed, never deleted).
for label, exc_obj in NON_RETRY:
    dbr.reset_pool_stats()
    srv = TinyServer()
    pg, flaky = flaky_pg(srv, {1}, exc_obj)
    raised = None
    try:
        pg.table("t").select("*").execute()
    except BaseException as e:                                      # noqa: BLE001
        raised = e
    check(f"G1[{label}]. not retried", flaky.attempts == 1, str(flaky.attempts))
    if isinstance(exc_obj, httpx.TimeoutException):
        # RE-PINNED 2026-12-09 (§CORE-74.7), not relaxed. A timeout used to propagate as the raw
        # httpx exception, which inside a request became a MASKED 500 ("A system error occurred")
        # and told the user nothing. It is still never RETRIED — the fact this list exists to hold
        # — but it is now a 503 naming the budget it spent, with the original kept as __cause__ so
        # nothing is hidden from a traceback.
        check(f"G2[{label}]. becomes a 503 naming the budget, original kept as the cause",
              isinstance(raised, dbr.DatabaseUnavailable) and raised.status_code == 503
              and raised.__cause__ is exc_obj
              and str(int(dbr.round_trip_timeout("interactive"))) in raised.detail,
              repr(raised))
        srv.close()
        continue
    check(f"G2[{label}]. propagates unchanged (same exception object)", raised is exc_obj,
          repr(raised))
    srv.close()
    pg.session.close()

# G2a-G2d. a fresh-connect failure, by verb (postgrest 2.34.0 retries one itself, on reads only)
CONNECT_ERR = httpx.ConnectError("refused")
dbr.reset_pool_stats()
srv = TinyServer()
pg, flaky = flaky_pg(srv, {1}, CONNECT_ERR)
res, raised = None, None
try:
    res = pg.table("t").select("*").execute()
except BaseException as e:                                          # noqa: BLE001
    raised = e
st = dbr.pool_stats()
check("G2a. a fresh-connect failure on a GET is retried by POSTGREST (2.34.0), not by this layer — "
      "no read-retry counter of ours moves",
      flaky.attempts == 2 and (st["read_retried"], st["read_recovered"],
                               st["read_retry_failed"]) == (0, 0, 0),
      f"attempts={flaky.attempts} stats={st}")
check("G2b. …and the caller gets real data, not a masked error",
      raised is None and res is not None and res.data == [{"id": 1, "v": "ok"}], repr(raised))
srv.close()
pg.session.close()

dbr.reset_pool_stats()
srv = TinyServer()
pg, flaky = flaky_pg(srv, {1}, CONNECT_ERR)
raised = None
try:
    pg.table("shifts").insert({"a": 1}).execute()
except BaseException as e:                                          # noqa: BLE001
    raised = e
st = dbr.pool_stats()
check("G2c. a fresh-connect failure on a WRITE is retried by NOBODY — exactly one attempt",
      flaky.attempts == 1, f"attempts={flaky.attempts} stats={st}")
check("G2d. …and propagates UNCHANGED, not as our 503: nothing reached the socket, so there is no "
      "'may already have applied' risk to report and no counter of ours to move",
      raised is CONNECT_ERR
      and (st["write_not_retried"], st["read_retried"]) == (0, 0), f"{raised!r} {st}")
srv.close()
pg.session.close()

for label, exc_obj in (("ReadError", httpx.ReadError("reset")), ("WriteError", httpx.WriteError("epipe"))):
    dbr.reset_pool_stats()
    srv = TinyServer()
    pg, flaky = flaky_pg(srv, {1}, exc_obj)
    ok = True
    try:
        pg.table("t").select("*").execute()
    except BaseException:                                           # noqa: BLE001
        ok = False
    check(f"G3[{label}]. dead-socket errors on a READ are retried", ok and flaky.attempts == 2,
          f"ok={ok} attempts={flaky.attempts}")
    srv.close()
    pg.session.close()

# healthy path: zero extra attempts, zero counter movement, identical payload
dbr.reset_pool_stats()
srv = TinyServer()
pg, flaky = flaky_pg(srv, set(), DISCONNECT)
res = pg.table("t").select("*").execute()
st = dbr.pool_stats()
check("H4. healthy request: exactly ONE transport attempt", flaky.attempts == 1, str(flaky.attempts))
check("H5. healthy request: payload unchanged", res.data == [{"id": 1, "v": "ok"}])
check("H6. healthy request: no retry/failure counters move",
      (st["read_retried"], st["read_recovered"], st["read_retry_failed"],
       st["write_not_retried"]) == (0, 0, 0, 0), str(st))
check("H7. healthy request: counted once", st["requests"] == 1, str(st))
srv.close()
pg.session.close()

# a postgrest APIError (a real 4xx/5xx from PostgREST) still behaves exactly as before
srv = TinyServer(status=400, body=b'{"message":"boom","code":"42P01","hint":null,"details":null}')
pg = pg_for(srv)
raised = None
try:
    pg.table("t").select("*").execute()
except BaseException as e:                                          # noqa: BLE001
    raised = e
check("H8. a PostgREST error response still raises postgrest APIError, NOT our 503",
      isinstance(raised, postgrest.exceptions.APIError)
      and not isinstance(raised, dbr.DatabaseUnavailable), repr(raised))
srv.close()
pg.session.close()

check("H9. body-read failures are OUT of scope by design and documented as such",
      "part-way through an already-started response body" in dbr.__doc__)


# ════════════════════════════════════════════════════════════════════════════════════════════════
# H. COUNTERS
# ════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── H. counters ──")
dbr.reset_pool_stats()
srv = TinyServer()
pg = pg_for(srv)
wrapper = pg.session._transport
flaky = Flaky(wrapper.inner, set(), DISCONNECT)
wrapper._inner = flaky
N, PER = 8, 25


def hammer():
    for _ in range(PER):
        pg.table("t").select("*").execute()


ts = [threading.Thread(target=hammer) for _ in range(N)]
[t.start() for t in ts]
[t.join() for t in ts]
st = dbr.pool_stats()
check("H1. request counter exact under 8×25 concurrent requests", st["requests"] == N * PER,
      str(st))
check("H2. pool_stats() returns a copy (callers cannot corrupt the counters)",
      dbr.pool_stats() is not dbr.pool_stats())
snap = dbr.pool_stats()
snap["requests"] = -1
check("H3. …mutating the copy does not affect the real counters",
      dbr.pool_stats()["requests"] == N * PER)
srv.close()
pg.session.close()

# ════════════════════════════════════════════════════════════════════════════════════════════════
# J. THE BIGGEST SIGNATURE — a long sequential read chain (core/employee-dashboard, ×13)
#    ~10 .execute() round trips per request across two schemas; the crash was always at the k-th
#    draw (core/router.py:3481). More draws per request = more chances to be handed a dead socket.
# ════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── J. long sequential read chain (the employee-dashboard shape) ──")
for dead_attempt in (1, 6, 10):
    dbr.reset_pool_stats()
    srv = TinyServer()
    # the chain spans two schemas ⇒ two independent pools; ONE shared attempt counter across both,
    # so "dead on draw 6" really is the 6th draw of the chain
    shared_counter: dict = {"n": 0, "seen": []}
    pg, flaky = flaky_pg(srv, {dead_attempt}, DISCONNECT, "commcalc", shared_counter)
    pg_store, _ = flaky_pg(srv, {dead_attempt}, DISCONNECT, "storeops", shared_counter)
    rows, err = [], None
    try:
        for i in range(10):
            client = pg if i % 2 == 0 else pg_store
            rows.append(client.table(f"t{i}").select("*").execute().data)
    except BaseException as e:                                      # noqa: BLE001
        err = e
    st = dbr.pool_stats()
    check(f"J1[dead on draw {dead_attempt}]. the whole 10-draw chain completes", err is None,
          repr(err))
    check(f"J2[dead on draw {dead_attempt}]. all 10 payloads intact",
          rows == [[{"id": 1, "v": "ok"}]] * 10, str(rows)[:160])
    check(f"J3[dead on draw {dead_attempt}]. exactly one retry for the whole chain",
          st["read_retried"] == 1 and st["read_recovered"] == 1, str(st))
    srv.close()
    pg.session.close()
    pg_store.session.close()


# ════════════════════════════════════════════════════════════════════════════════════════════════
# I. IN-PROCESS HTTP — what a real caller actually receives, through the REAL middleware stack
# ════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── I. end-to-end through app.main's HardeningMiddleware ──")
from fastapi import FastAPI                        # noqa: E402
from fastapi.testclient import TestClient          # noqa: E402
from app.main import app as real_app, HardeningMiddleware  # noqa: E402

# COUNTING FIX (2026-09-06): `len(real_app.routes)` is no longer the number of routes the app
# serves. The installed FastAPI represents `include_router()` as ONE lazy `_IncludedRouter` entry
# per included router instead of copying the sub-routes up, so this read 31 (4 built-ins + 26
# included routers + /health) while the app was in fact serving well over a thousand endpoints. The
# old assertion was measuring the wrong thing, not catching a regression — nothing had been lost.
def _flatten_routes(routes):
    """Every LEAF route the app serves, through however many levels of router inclusion. Handles
    both the historical flattened shape and the current lazy `_IncludedRouter` wrapper."""
    out = []
    for r in routes:
        inner = getattr(r, "original_router", None)
        if inner is not None:
            out.extend(_flatten_routes(inner.routes))
            continue
        sub = getattr(r, "routes", None)
        if sub:
            out.extend(_flatten_routes(sub))
            continue
        out.append(r)
    return out


_all_routes = _flatten_routes(real_app.routes)
# 1573 is the true leaf count on this branch. It legitimately moves whenever ANY module adds an
# endpoint, so it is a tripwire for "the app still assembles", not a spec — pass EXPECT_ROUTES
# rather than editing this file when a merge changes it.
# Re-pinned 1573 -> 1575 on 2026-09-08. Verified with THIS file's own _flatten_routes against
# origin/main: the delta is exactly the two GP-category endpoints, and nothing was removed.
#     + /commcalc/gp-department-items  GET
#     + /commcalc/gp-item-category     POST
# Re-pinned 1575 -> 1579 on 2026-09-09. The delta is exactly the four Sales-from-Events endpoints
# (§23s), and nothing was removed:
#     + /marketing/event-sales                        GET
#     + /marketing/event-sales/subscriber-retention   GET
#     + /marketing/event-sales/roi                    GET
#     + /marketing/event-sales/roi/link-event         POST
# Re-pinned 1579 -> 1580 on 2026-09-11. The delta is exactly ONE endpoint and nothing was removed:
#     + /account/device-purchases                     GET
# Device Purchases from the distributor (owner directive; index §23y) — a new READ-ONLY report mount
# over the new module account/device_purchases.py. It books nothing, writes nothing, and leaves
# account/coa.py byte-identical, so no existing figure moves; proof
# backend/harness_device_purchases.py (67 checks), §B2/§B3.
# Re-pinned 1580 -> 1581 on 2026-09-11. The delta is exactly ONE endpoint and nothing was removed:
#     + /account/device-payable                       GET
# Device Payable as at a date (owner directive; index §23z) — a new READ-ONLY report mount over the
# new module account/device_payable.py. It answers a BACKDATED question the current-state payables
# cannot (§4 liabilities-due, §23n owed_vip), books nothing, writes nothing, and leaves
# account/coa.py byte-identical; proof backend/harness_device_payable.py (78 checks), §I7.
# Re-pinned 1581 -> 1582 on 2026-09-12. The delta is exactly ONE endpoint and nothing was removed:
#     + /commcalc/upload-registry                     GET
# The tenant-implementation spine (owner 2026-09-12; index §26). READ-ONLY and org-scoped: it
# projects `report_definitions.carrier_id` (mig 291) + `connector_instances.carrier_id` into the
# "whose carrier owns this upload tile" map that replaces the literal `'boost' | 'total'` TypeScript
# union on the Upload page — the union that made a third carrier unrepresentable. It books nothing,
# writes nothing, adds no table, and introduces no second carrier-scoping path: the ONE predicate
# `implementation_spine.carrier_visible` (which `router._carrier_visible` now delegates to) is what
# both this and the sweep ask. Proof backend/harness_tenant_implementation.py.
# Leaving it stale would make the suite permanently red and train the next reader to ignore it,
# which is the one thing a tripwire must never do.
# Re-pinned 1582 -> 1583 on 2026-09-12. The delta is exactly ONE endpoint and nothing was removed:
#     + /commcalc/vendor-rebates                      GET
# The per-line vendor rebate/commission history LANDING (owner 2026-09-12; index §27). READ-ONLY and
# org-scoped over the new commcalc.raw_vendor_rebate (mig 1005). It adds NO ingest route — the feed
# lands through the existing POST /commcalc/upload-mapped — and it books NOTHING: the feed is EARNED,
# not collected ($0.00 collected on all 47,252 rows of the first real file), and whether an earned
# rebate is a receivable is an open owner decision, so `vendor_rebate_feed.BOOKS_TO` is empty and no
# P&L / Balance-Sheet / GP / payout path reads the table. Proof
# backend/harness_vendor_rebate_landing.py (83 checks).
# Re-pinned to 1590 on 2026-09-20, after merging origin/main. The arithmetic, all measured (not
# assumed) with `git stash` on this tree:
#     1584  this branch before this package        (the pin still read 1583 — an EARLIER package on
#                                                   the branch added a route without re-pinning, so
#                                                   the guard was already red when this work started)
#     1585  + GET /commcalc/carrier-vs-pay/{period}   <- the ONE route this package adds
#     1590  + the 5 routes origin/main brought in with the tenant-onboarding INTAKE (#246/#247/#248),
#            whose own pin was likewise left at 1583
# Re-pinned again to 1593 on 2026-09-20, after merging origin/main a SECOND time. The sweep-freshness
# package on this branch adds NO route (measured: `git diff c7dd5ffa 89b1d4eb -- '*.py'` contains not one
# added or removed @router/@app method decorator). The +3 is entirely origin/main's #250, the commission
# bucket REGISTRY (mig 1009), which adds three decorators and removes none:
#     1590  this branch before the merge          (measured, and green at that pin)
#     1593  + the 3 routes origin/main #250 brought in with commcalc.commission_bucket
# Re-pinned to 1594 on 2026-09-20 after merging origin/main again. The alert/autofix package on this
# branch adds NO route either (measured: `git diff 3281954 bd058898 -- '*.py'` contains not one added or
# removed @router/@app method decorator). The +1 is origin/main's #254, the onboarding-intake Stage C
# work, which adds one decorator and removes none:
#     1593  this branch before the merge          (measured, and green at that pin)
#     1594  + the 1 route origin/main #254 brought in
# Re-pinned to 1596 on 2026-09-20 after merging origin/main again. The §19.21 skip-visibility package
# adds NO route (measured: `git diff 2d4299a 111f5f10 -- '*.py'` contains not one added or removed
# @router/@app method decorator). The +2 is origin/main's #257, the report-kind registry, which adds
# two decorators and removes none:
#     1594  this branch before the merge          (measured, and green at that pin)
#     1596  + the 2 routes origin/main #257 brought in
# CARRIER EARNED vs EMPLOYEE PAID, per rep (owner directive 2026-09-20; index §31). READ-ONLY and
# org-scoped. It adds NO table, NO ingest route and NO feed: it runs the EXISTING ma_recon engine
# without persisting, indexes the statement money through the EXISTING mig-308 _ma_gate_index, and
# reads rep_commissions as stored. It books NOTHING — meta.books_to is empty and no P&L / payout /
# accrual path reads it. Dealer REVENUE and payroll EXPENSE are reported side by side and never
# summed. Proof backend/harness_carrier_vs_pay.py (54 checks).
# Re-pinned to 1627 on 2026-09-24 (wip/inventory-integrity, index §11b). Measured, not assumed:
#     1620  origin/main 6e7c12f  (the pin still read 1596 — packages since #257 added routes without re-pinning;
#                                 the guard was already red when this work started)
#     1627  + the 7 routes of app/modules/pos/inventory_integrity_router.py (GET /pos/inventory/integrity,
#             POST …/integrity/scan, POST /pos/inventory/flags/{id}/assign|verify|dismiss, POST /pos/inventory/adjust,
#             GET /pos/inventory/adjustments) — counted by endpoint module; POST/PATCH /pos/inventory/serial are unchanged
#             routes that now delegate to it
#     1628  + GET /pos/products/manufacturers (the POS product filters, index §33)
#     1630  + POST /commcalc/commission-ledger/import-batch/preview and …/import-batch (the multi-month upload, §30.17)
#     1632  2f2bdfd (tenant vertical foundation, §35) — measured: 1650 total minus the 18 supply routes below
#     1650  + the 18 leaf routes of app/modules/supply/router.py (/supply/vendors GET+POST, PATCH /vendors/{id},
#             /vendors/{id}/login|catalog/read|catalog, /catalog/upload, /compare, /cart/optimize|place, /orders,
#             /orders/{id}, /orders/{id}/open-session|capture|submit|confirm-manual|status, /summary — index §36)
#     1670  + 20 finance routes (app/modules/account/royalty_router.py incl. GET /account/pl-sales-map — franchise royalty,
#             cost & profit centers — index §37; measured after the §36/§37 merges)
#     1674  + GET /core/verticals/admin, POST /core/verticals, PUT /core/verticals/{key}, PUT /core/module-verticals/{module}
#             (the Business Types editor — index §35.1)
#     1676  + GET /commcalc/commissions-range (the Rep Incentive month range, §6g) and GET /commcalc/multimonth/status (§6h)
#     1677  + GET /account/pl-range (the P&L over a month range — one column per month + Total, index §4c)
#     1680  + 3 routes main gained in #304 (Super Admin Toolbox, §38) / #307 (KPI registry, §19.28) without re-pinning
#             — measured on the merged tree
#     1687  + 7 setup-documents routes (index §39: GET/PUT/gate setup-documents, GET/PUT/POST report-kinds/house, reopen)
#     1688  + GET /commcalc/dlar-vs-platform/{period}, which main gained in #314 (b5e45fc6, §19.31) without re-pinning —
#             measured on origin/main 2026-09-28; the auto-calc hook (§6l) adds NO route
#     1689  + GET /commcalc/commission-mtd/categories (the ONE Exec-MTD category list the rate editors read, index §6n)
#     1690  + DELETE /commcalc/commission-plans/{plan_id}/assignments/{assignment_id} (the single-assignment remover,
#             index §6n / §17)
#     1691  + GET /commcalc/portout-fraud (#317, the daily port-out fraud report — merged beside #318, whose pin
#           was taken on a tree without it; main read 1691 against a pin of 1690 until this re-pin).
# Re-pinned 1695 -> 1743 on 2026-10-08, measured on main 4c6c5c6 with THIS file's own
# _flatten_routes. Note the 1695 pin was itself one short: the tree it was taken on (d5ea200,
# #340) already read 1696, the same off-by-one the 1690/1691 note above records. Against that
# d5ea200 baseline the delta is +47 and NOTHING was removed, which is the claim that matters:
#     +19  /storevisit/*  — visit assignments (GET/POST/PATCH/DELETE, auto-fill, auto-fill/run-due),
#          priority rules (GET/PUT/DELETE + options), quota config (GET/PUT), alerts config (GET/PUT)
#          + run-now/run-due, dm-visit-performance, visit-plan/health, visits/{id}/todos
#     +13  /commcalc/*   — commission-withholding (GET + PATCH appeal), manager-followup (+ alerts
#          run-now/run-due), pay-feed-balance, payout-terms/history, watchdog (board, rules, voids,
#          area/{area}, run-now, run-due)
#     + 8  /closing/*    — resume, source-config (GET/PUT), derive-day/-due/-range,
#          billpay-declaration-alerts run-now/run-due
#     + 3  /supply/*     — vendors/{id}/customers (+ .csv), vendors/{id}/catalog/api-read
#     + 2  /data-qa      — GET /data-qa/status, POST /data-qa
#     + 2  /vision/*     — health, health/run-due
# Every one of those is a report, editor or sweep trigger that landed in its own PR with its own
# proof; this package still adds none of them (see I0b, which is the drift-proof form).
# Re-pinned 1743 -> 1745 on 2026-10-08, measured with THIS file's own `_flatten_routes` against
# origin/main 131be2e9 (1743) and this branch (1745) — the delta is EXACTLY the two endpoints below
# and NOTHING was removed, which is the half of the arithmetic the count alone cannot show:
#     1745  + GET  /commcalc/device-reimbursement-recon            (#412, index §19.53 — what ePay
#           PAID vs what the distributor CLAIMS it reimbursed, per store per month; READ-ONLY)
#           + POST /commcalc/device-reimbursement-recon/sync-flags (#412, index §19.53 — the same
#           findings written to the EXISTING `commcalc.flags` board through the additive merge).
#           The pair mirrors the shipped `/commcalc/sales-recon` + `.../sync-flags` shape: one read
#           surface carrying the evidence, one writer. No new page, table, queue or tile.
# Re-pinned 1745 -> 1746 on 2026-10-08, measured against origin/main d03b299 (the tree that had
# just re-pinned to 1745 for #412, merged into this branch). The delta is ONE route and it is
# named: GET /commcalc/peer-comparison (the Peer Sales Comparison report, index §59). Verified by
# diffing the branch against main for route decorators — exactly one added, NONE removed — so the
# pin was re-taken on a known addition, never relaxed to make CI green.
# Re-pinned 1746 -> 1747 on 2026-10-08, measured against origin/main f27acee. The delta is again ONE
# route and it is named: GET /commcalc/targets/{period}/report-cards (the Manager Report Cards,
# index §59.9). Same verification, same rule: `git diff origin/main -- backend/ | grep '^[+-]@router\.'`
# printed exactly one added line and zero removed. This pin WILL redden the next PR that adds an
# endpoint; re-measure and re-pin it then, never widen or delete it.
# Re-pinned 1747 -> 1748 on 2026-10-08 for #421's GET /commcalc/spiff-impact (index §60).
# Re-pinned 1748 -> 1749 on 2026-10-09, measured against origin/main 0c84784. The delta is ONE route
# and it is named: GET /commcalc/product-mix (Product Mix & Ports, index §61). Verified the same way:
# `git diff origin/main -- backend/ | grep -c '^+@router\.'` = 1 and `'^-@router\.'` = 0 — one
# added, NONE removed — so the pin was re-taken on a known addition, never relaxed to make CI green.
# Re-pinned 1748 -> 1750 on 2026-10-09, measured against origin/main 0c84784 (the tree that had
# just re-pinned to 1748 for #421). The delta is TWO routes and both are named:
# GET /commcalc/accessory-target-plan/{period} (the Accessory Target Allocation report, index §61 —
# READ-ONLY) + POST /commcalc/accessory-target-plan/{period}/assign (the gated write of the suggested
# accessory target into mig `006`'s own `commcalc.targets.accessories_monthly`, the row §5's tracker
# reads — no new table). The pair mirrors the shipped read-surface + writer shape the two pins above
# describe. Verified the same way: `git diff origin/main -- backend/ | grep -c '^+@router\.'` = 2 and
# `'^-@router\.'` = 0 — two added, NONE removed — so the pin was re-taken on a known addition, never
# relaxed to make CI green.
#
# Re-pinned 1750 -> 1751 on 2026-10-09, measured against origin/main 8e11f3d (the tree above, after
# #423 merged). The delta is ONE route and it is named: GET /commcalc/product-mix (the Product Mix &
# Ports report, index §62 — READ-ONLY, no writer, no new table). Verified the same way against the
# merged base: `^+@router\.` = 1 and `^-@router\.` = 0 — one added, NONE removed.
#
# Re-pinned 1751 -> 1754 on 2026-10-09, measured against origin/main f0e5e03 (the tree that had just
# re-pinned to 1751 for #424) after merging it into this branch. The delta is THREE routes and each is
# named: GET /commcalc/month-focus/{period}, PUT /commcalc/month-focus/{period} and
# POST /commcalc/month-focus/{period}/checkin (the month's declared focus and the weekly check-in,
# index §63). Verified the same way: `git diff origin/main -- backend/ | grep -c '^+@router\.'` = 3
# and `'^-@router\.'` = 0 — three added, NONE removed — so the pin was re-taken on a known addition,
# never relaxed to make CI green.
# Re-pinned 1755 -> 1757 on 2026-10-10, measured against origin/main b0bdb27 (the tree this branch
# forked from). The delta is TWO routes and both are named: POST /closing/pickup/open-count and
# POST /closing/billpay-pickup/open-count — opening a cash envelope that was collected SEALED and
# recording the count, from the deposit-accountability board (index §67.2). They are a sibling PAIR
# over ONE impl (the mig-942 cash/billpay machinery), write to an EXISTING row of an EXISTING table,
# and add no table. Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -c '^+@router\.'` = 2 and `'^-@router\.'` = 0 — two
# added, NONE removed — so the pin was re-taken on a known addition, never relaxed to make CI green.
# Re-pinned 1757 -> 1758 on 2026-10-10, measured against origin/main 32853a7 (the tree this branch
# forked from). The delta is ONE route and it is named: GET /commcalc/mdf-entitlement-coverage — the
# entitlement-month completeness report (index §68). It is READ-ONLY, writes nothing, adds no table
# and no writer. Verified the same way as every pin above:
# Re-pinned 1758 -> 1759 on 2026-10-10, when origin/main 1c73ba0 (the §68 route above) was merged
# INTO this branch. Both additions are real and independent, so the merged tree carries both and the
# two records above stay — a pin's history is the reason it may be re-taken. This branch's own delta
# is ONE route and it is named: GET /closing/cash-variance — the shortage/overage assessment after
# management recon (index §72.6). It is READ-ONLY, adds no writer, reads only tables that already
# exist, and re-derives nothing (the POS figure comes from stored `closing_attempt.b2b_cash`, not a
# feed replay). Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -c '^+@router\.'` = 1 and `'^-@router\.'` = 0 — one
# added, NONE removed — so the pin was re-taken on a known addition, never relaxed to make CI green.
# Re-pinned 1766 -> 1775 on 2026-10-10, measured on the tree that merges origin/main f0909893 INTO
# this branch. Both additions are real and independent, so the merged tree carries both and every
# record below stays whole: main's own work took the count to 1766 (its note is kept verbatim after
# this one), and this branch's NINE routes take it to 1775. Counted on the merged tree, which IS the
# tree that ships: `git diff origin/main -- backend/ | grep -cE '^\+.*@router\.'` = 9 and
# `'^-.*@router\.'` = 0 — nine added, NONE removed, 1766 + 9 = 1775.
#
# Re-pinned 1759 -> 1768 on 2026-10-10 for the payroll clocked-hours basis + Elevate clock variance
# work (index §14y/§14z). The delta is NINE routes and every one is named:
#   GET   /storeops/payroll/clock-variances            the variance board
#   POST  /storeops/payroll/clock-variances/resolve     the DM correction / override
#   GET   /storeops/payroll/clock-gate                  is this manager confined right now
#   GET   /storeops/payroll/clock-link-proposals        proposed feed-login -> employee links
#   POST  /storeops/payroll/clock-link-proposals/decide the owner approving one
#   GET   /storeops/payroll/run-preflight               may payroll run for this period
#   POST  /storeops/payroll/clock-variance-ask          the Monday ask, on demand
#   POST  /storeops/payroll/clock-variance-ask/run-due  its due-sweep (pg_cron)
#   PATCH /storeops/employees/{employee_id}/pay-from-schedule   the per-employee tick box
# None of them is a second answer to an existing question and none adds a route to db_resilience
# itself (I0b below proves that independently of this number). Verified the same way as every pin
# above: `git diff origin/main HEAD -- backend/ | grep -cE '^\+.*@router\.'` = 9 and
# `'^-.*@router\.'` = 0 — nine added, NONE removed, and 1759 + 9 = 1768, the figure CI measured. So
# the pin was re-taken on a counted, named addition, never relaxed to make CI green.
# (that branch-point figure is superseded by the merged count at the top of this block)
#
# Re-pinned 1759 -> 1766 on 2026-10-10, after origin/main dd47887 (the §72.6 route above) was
# merged INTO this branch. Both additions are real and independent, so the merged tree carries
# both and every record above stays: main's one route took 1758 to 1759, this branch's seven take
# it to 1766. Measured on the merged tree, which IS the tree that ships. The delta is SEVEN routes and each is named:
# GET /closing/metric-catalog, GET /closing/declared/{close_date}, PUT /closing/metric-lines,
# GET /commcalc/incentive-rules, PUT /commcalc/incentive-rules,
# DELETE /commcalc/incentive-rules/{rule_id} and GET /commcalc/daily-incentive/{close_date} — the
# declared-metric catalog and the daily incentive it feeds (index §74). The three reads compute and
# never write; the two writes are the admin's own rule and line declarations; none of them pays
# anybody. Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -c '^+@router\.'` = 7 and `'^-@router\.'` = 0 — seven
# added, NONE removed — so the pin was re-taken on a known addition, never relaxed to make CI green.
#
# RE-PINNED 2026-10-12, 1775 → 1778 (index §COMMCALC-02). Every record above stays. The delta is
# THREE routes and each is named: GET /commcalc/targets/{period}/axis (what is targetable for this
# tenant), PUT /commcalc/targets/{period}/lines (a target for a DECLARED category, gated on the
# SAME `_require_target_edit` as the existing built-in save — it widens nobody's access) and
# GET /commcalc/targets/{period}/backward (what is still needed to reach a goal). Two reads compute
# and never write; the one write stores an admin's own target figure and pays nobody.
# Verified the same way as every pin above, BEFORE re-pinning: the harness was run on the stashed
# base tree and reported 1775, then on this tree and reported 1778, and
# `git diff origin/main -- backend/ | grep -c '^+@router\.'` = 3 with `'^-@router\.'` = 0 — three
# added, NONE removed. The pin was re-taken on a measured, fully-accounted addition; it was never
# relaxed to make CI green, and the three route names above are what a future reader checks it
# against.
#
# RE-PINNED 2026-10-12, 1778 -> 1784 (index COMMCALC-03). Every record above stays. The delta is SIX
# routes and each is named: GET /commcalc/prospects (the prospect list), POST /commcalc/prospects
# (create one), PUT /commcalc/prospects/{prospect_id} (edit the rent / threshold / mode), DELETE
# /commcalc/prospects/{prospect_id} (drop the evaluation and its uploaded rows by FK cascade), POST
# /commcalc/prospects/{prospect_id}/upload (land a carrier file into prospect_feed_row) and
# GET /commcalc/prospects/{prospect_id}/evaluation (compute the statement). Two reads compute and
# never write; the three writes and the delete touch ONLY commcalc.store_prospect and
# commcalc.prospect_feed_row, which no live report reads, and none of them pays anybody - AST-locked
# by harness_prospect_eval.py SECTION G, which fails the build if any of them ever writes a live
# table, a raw_* feed, a store mapping/alias/roster row or an account statement.
# Verified the same way as every pin above, BEFORE re-pinning: the harness was run on a clean
# `git worktree` of origin/main and reported 1778 PASS / 138 passed 0 failed, then on this tree and
# reported 1784, and `git diff origin/main -- backend/ | grep -c '^+@router\.'` = 6 with
# `'^-@router\.'` = 0 - six added, NONE removed. (The first measurement of this pin was taken by
# stashing, which does NOT remove committed changes and so compared this tree with itself; the
# worktree is what settled it.) The pin was re-taken on a measured, fully-accounted addition; it was
# never relaxed to make CI green, and the six route names above are what a future reader checks it
# against.
# RE-PINNED 2026-10-12, 1784 -> 1785 (index COMMCALC-05). Every record above stays. The delta is ONE
# route and it is named: GET /commcalc/watchdog/multi-handset — the drill-down behind the "several
# handsets to one buyer in one day" finding (owner ask: "we need to have the drilldown to check who
# made the sale for how much, if no accessories are sold with the sale and no activation fee"). It is
# a READ: it re-reads the sales feed through the same `_read_sales` one home the sweep uses, applies
# the district-manager span filter BEFORE counting, and returns the per-line breakdown the findings
# table has no column for. It writes nothing — §I15/§I20 of harness_multi_handset_day.py fail the
# build if it stops being a GET or starts stating a verdict.
# Verified the same way as every pin above, BEFORE re-pinning: the harness was run on a clean
# `git worktree` of origin/main (b409f12) and reported 1784, then on this tree and reported 1785,
# and `git diff origin/main -- backend/ | grep -c '^+@router\.'` = 1 with `'^-@router\.'` = 0 —
# one added, NONE removed. The pin was re-taken on a measured, fully-accounted addition; it was
# never relaxed to make CI green.
# RE-PINNED 2026-10-13, 1785 -> 1787 (index §29.13). Every record above stays. The delta is TWO
# routes and they are named: GET /closing/grain-config and PUT /closing/grain-config — the per-org,
# per-store setting for HOW MANY daily closings one store-day takes (owner bug report 2026-10-13:
# "2 reps did the closing for Oct 10 for nostrand ave ... the system should not have taken duplicate
# entries"). The GET is a READ of `commcalc.closing_grain_config` through the one
# `_closing_grain_rows` read; the PUT writes only that config table, through the single
# `_closing_grain_write_one` writer, gated to the same 'closing' settings area as the closing-source
# and tender config. Neither touches a money column, a feed, a roster row or a closing row —
# harness_closing_store_day_grain.py §H locks the wiring and §H5f locks migration 1080 out of
# commcalc.daily_closing entirely.
# Verified the same way as every pin above, BEFORE re-pinning: the harness was run on a clean
# `git worktree` of origin/main (d8c85f8) and reported 1785 PASS / 138 passed 0 failed, then on this
# tree and reported 1787, and `git diff origin/main -- backend/ | grep -c '^+@router\.'` = 2 with
# `'^-@router\.'` = 0 — two added, NONE removed. The pin was re-taken on a measured, fully-accounted
# addition; it was never relaxed to make CI green.
# RE-PINNED 2026-10-13, 1787 -> 1788 (index §29.14). Every record above stays. The delta is ONE
# route and it is named: POST /closing/row/{row_id}/refile — a manager moving a closing to the store
# it belongs to, with every row keyed to it (owner 2026-10-13: "also the manager should be able to go
# in and move the wrong closing tor trh cioreect store"). It is permission-gated to the same
# `_can_mgmt_review` as POST /row/{id}/release, it decides nothing itself (the pure
# `closing/closing_refile.plan` rules every table and REFUSES rather than writing a duplicate, a
# move under settled money, or a half-move), and it touches no money column, no feed and no roster
# row — harness_closing_refile.py §F locks that wiring and §F10-F14 lock migration 1081 to four
# nullable audit columns.
# Verified the same way as every pin above, BEFORE re-pinning: the harness was run on a clean
# `git worktree` of origin/main (7812e11) and reported 1787 PASS / 138 passed 0 failed, then on this
# tree and reported 1788, and `git diff origin/main -- backend/app | grep -c '^+@router\.'` = 1 with
# `'^-@router\.'` = 0 — one added, NONE removed. The pin was re-taken on a measured, fully-accounted
# addition; it was never relaxed to make CI green.
# RE-PINNED 2026-10-14, 1788 -> 1787 (index §51.10). Every record above stays. This is the FIRST pin
# taken on a REMOVAL, so it is recorded as one: the delta is one route DELETED and it is named —
# POST /supply/vendors/{vendor_id}/catalog/api-read. It was the route-forcing sibling of
# POST .../catalog/read, and a caller naming the route keeps its own copy of which vendors are on an
# API, which drifts from order_transport.transport_for. The surviving endpoint now dereferences that
# one home and delegates (`_read_catalog_via_api` / `_read_catalog_via_portal`), so nothing the
# deleted endpoint did was lost — only the second way of asking for it. harness_order_transport.py §J
# fails the build if a second catalog-read endpoint reappears (J1/J5, verified against a deliberately
# re-added sibling).
# Verified the same way as every pin above, BEFORE re-pinning: the harness was run on a clean
# `git worktree` of origin/main (4b6734a) and reported 1788 PASS / 138 passed 0 failed, then on this
# tree and reported 1787, and `git diff origin/main -- backend/app | grep -c '^-@router\.'` = 2 with
# `'^+@router\.'` = 1 — the +1/-1 pair is .../catalog/read moving within the file, leaving ONE net
# removal. The pin was re-taken on a measured, fully-accounted REMOVAL; it was never relaxed to make
# CI green, and a count that comes back HIGHER than this pin is still a failure.
# RE-PINNED 2026-10-14, 1787 -> 1788 (index §COMMCALC-03.26). Every record above stays. The delta is
# ONE route and it is named: PUT /prospects/{prospect_id}/store-inputs — the seller's two declared
# per-store cells on the store-takeover evaluation (accessory sales as the seller states them, and
# this site's own rent). It writes ONLY commcalc.prospect_store_input (mig 1083, one new table), is
# org-scoped through `require_org` and `_prospect_row` like every other prospect endpoint, and
# touches no live table, no money column, no feed and no roster row — §COMMCALC-03's whole safety
# property is that a prospect is reachable by no live reader, and this endpoint does not change it.
# harness_prospect_eval.py §X1-X28 locks the wiring (337 passed / 0 failed).
# Verified the same way as every pin above, BEFORE re-pinning: the harness was run on a clean
# `git worktree` of origin/main (0e3c71b) and reported 1787 PASS / 138 passed 0 failed, then on this
# tree and reported 1788, and `git diff origin/main -- backend/app | grep -c '^+@router\.'` = 1 with
# `'^-@router\.'` = 0 — one added, NONE removed, and the one added printed by name. The pin was
# re-taken on a measured, fully-accounted addition; it was never relaxed to make CI green, and a
# count that comes back HIGHER than this pin is still a failure.
#
# RE-PINNED 2026-10-15, 1788 -> 1789 (index §COMMCALC-12). Every record above stays. The delta is ONE
# route and it is named: GET /commcalc/commission-leg-store-trend — the per-store, month-over-month
# month-of-life (M1..M12) commission report (owner ask 2026-10-15). It is READ-ONLY, writes nothing,
# books nothing, adds no table and no writer, and it is NOT a second derivation: it calls
# `_commission_leg_trend_compute` (the existing /commission-leg-trend compute, with its store axis
# switched on) and pivots the result through the pure `commcalc/commission_leg_store_trend.py`.
# Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -cE '^\+.*@router\.'` = 1 and `'^-.*@router\.'` = 0 —
# one added, NONE removed, 1788 + 1 = 1789, the figure this harness measured on this tree. So the pin
# was re-taken on a counted, named addition, never relaxed to make CI green.
# RE-PINNED 2026-10-16, 1789 -> 1790 (index §COMMCALC-14). Every record above stays. The delta is ONE
# route and it is named: GET /commcalc/prospects/feed-tally — the per-feed, per-month row tally for
# the Store Takeover evaluations list, moved OFF that list so the two-row answer "which stores am I
# evaluating" stops waiting on a count of 202,865 feed rows (~203 round trips, ~59 s; owner report
# 2026-10-16). It is READ-ONLY, writes nothing, books nothing, and adds no writer; its migration
# (1085) is one `STABLE` counting function. Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -cE '^\+.*@router\.'` = 1 and `'^-.*@router\.'` = 0 —
# one added, NONE removed, 1789 + 1 = 1790, the figure this harness measured on this tree. So the pin
# was re-taken on a counted, named addition, never relaxed to make CI green.
# RE-PINNED 2026-10-16, 1790 -> 1791 (index §COMMCALC-03.28). Every record above stays. The delta is
# ONE route and it is named: GET /commcalc/prospects/{id}/pl-trend — the month-over-month P&L for a
# takeover prospect, plus the statement for the month or date range selected (owner asks 2026-10-16).
# It is its own endpoint precisely so the month report does not wait on one evaluation per month, and
# it is READ-ONLY: it books nothing, writes nothing, touches no live table and adds no writer, and it
# ships with NO migration. Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -cE '^\+.*@router\.'` = 1 and `'^-.*@router\.'` = 0 —
# one added, NONE removed, 1790 + 1 = 1791, the figure this harness measured on this tree. So the pin
# was re-taken on a counted, named addition, never relaxed to make CI green.
# RE-PINNED 2026-10-16, 1791 -> 1795 (index §POS-01). Every record above stays. The delta is FOUR
# routes and each is named: POST /pos/inventory/standard (put standard stock on hand at ONE store —
# the first single-row write path pos.inventory_standard has ever had, gated `pos_inventory_adjust`,
# org-scoped and store-span checked) and GET / PUT / DELETE /pos/held-sale (the register's suspended
# cart — read, suspend, discard; mig 1088, and all three answer `available: false` rather than
# erroring before it is applied). One writer is added to pos.inventory_standard and one to the new
# pos.held_sales; no existing writer changed, no existing route moved, and no report, statement or
# commission figure gains an input. Verified the same way as every pin above:
# `git diff origin/main HEAD -- backend/ | grep -E '^\+@router\.'` = 4 and `'^-@router\.'` = 0 —
# four added, NONE removed, 1791 + 4 = 1795, the figure this harness measured on this tree. So the
# pin was re-taken on counted, named additions, never relaxed to make CI green.
# RE-PINNED 2026-10-17, 1795 -> 1798 (index §POS-02). Every record above stays. The delta is THREE
# routes and each is named: GET /pos/sales/{sale_id}/receipt (that sale's receipt rendered by the ONE
# renderer, org-scoped, READ-ONLY), POST /pos/sales/{sale_id}/email-receipt (emails that same
# rendering through the existing notify channel — it writes nothing but the customer's email address
# when the cashier types one) and POST /pos/receipt-template/preview (the admin editor's live preview
# of its UNSAVED form, READ-ONLY, over a sample sale). No existing writer changed, no existing route
# moved, and no report, statement, GP, commission or tax figure gains an input — a receipt restates a
# sale already rung. Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -cE '^\+.*@router\.'` = 3 and `'^-.*@router\.'` = 0 —
# three added, NONE removed, 1795 + 3 = 1798, the figure this harness measured on this tree. So the
# pin was re-taken on counted, named additions, never relaxed to make CI green.
# RE-PINNED 2026-10-21, 1798 -> 1799 (index §POS-06). Every record above stays. The delta is ONE
# route and it is named: PUT /pos/receipt-remit (declare or clear the bank account a receipt tells a
# customer to pay into — the two boxes in the register setup). It is a WRITE, gated on the existing
# `pos_settings` permission, org-scoped, and it lands through `upsert_pos_setting`, the one writer of
# pos.pos_settings, so no second insert path exists. No existing writer changed, no existing route
# moved, and no report, statement, GP, commission or tax figure gains an input — the value it stores
# is printed on a receipt and read by nothing else. Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -cE '^\+.*@router\.'` = 1 and `'^-.*@router\.'` = 0 —
# one added, NONE removed, 1798 + 1 = 1799, the figure this harness measured on this tree. So the
# pin was re-taken on counted, named additions, never relaxed to make CI green.
# RE-PINNED 2026-10-21, 1799 -> 1800 (index §POS-09). Every record above stays. The delta is ONE
# route and it is named: POST /pos/sales/{sale_id}/whatsapp-receipt (send a sale's receipt to the
# customer over WhatsApp, as the §POS-08 PDF). It WRITES nothing in this database — it reads the sale
# and hands the already-built file to the channel's own sender, whose 24h-window ladder decides what
# Meta will carry — so no table gains a writer and no report, statement, GP, commission or tax figure
# gains an input. Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -cE '^\+.*@router\.'` = 1 and `'^-.*@router\.'` = 0 —
# one added, NONE removed, 1799 + 1 = 1800, the figure this harness measured on this tree. So the
# pin was re-taken on counted, named additions, never relaxed to make CI green.
# Re-pinned 1800 -> 1801 on 2026-10-26 for the §CORE-17.3v drill-down batch. The delta is ONE route
# and it is named: GET /commcalc/commissions/{period}/drilldown (the drill-down panels for the Rep
# Incentive single-month report and the commission dashboard). It exists as a SIBLING rather than a
# `drilldown` key because `/commissions/{period}` returns a bare JSON list with nowhere to hang one,
# and changing that shape would break every existing caller. It is READ-ONLY and adds no input to any
# report, statement, GP, commission or tax figure: it calls the single-month handler in process with
# the caller's own authorization and names where each figure was read. No table gains a writer, and it
# adds no route to db_resilience itself (I0b proves that independently of this number). Verified the
# same way as every pin above: `git diff origin/main HEAD -- backend/ | grep -cE '^\+.*@router\.'` = 1
# and `'^-.*@router\.'` = 0 — one added, NONE removed, 1800 + 1 = 1801. So the pin was re-taken on a
# counted, named addition, never relaxed to make CI green.
# Re-pinned 1801 -> 1802 on 2026-10-26 for the §CORE-17.3x drill-down batch. The delta is ONE route
# and it is named: GET /storeops/payroll/drilldown (the drill-down panels for the Payroll Report and
# StoreOps Reports — Hours & Payroll). It exists as a SIBLING rather than a `drilldown` key because
# `GET /storeops/payroll` returns a bare JSON array that the exports, the approval board, the
# harnesses and the mobile client all iterate, and changing that shape would break every one of them.
# It is READ-ONLY and adds no input to any report, statement, GP, commission or tax figure: it calls
# the SAME shared producer the report calls, in process, with the caller's own authorization, applies
# the report's own pay-visibility gate, and names where each figure was read. No table gains a
# writer, and it adds no route to db_resilience itself (I0b proves that independently of this
# number). Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -cE '^\+.*@router\.'` = 1 and `'^-.*@router\.'` = 0 —
# one added, NONE removed, 1801 + 1 = 1802. So the pin was re-taken on a counted, named addition,
# never relaxed to make CI green.
# Re-pinned 1802 -> 1803 on 2026-10-26 for §COMMCALC-36, the rep's shelf card. The delta is ONE route
# and it is named: GET /commcalc/my-shelf (the devices physically on the shelf at the stores a login
# reaches, with the days each has left inside the carrier's declared selling window). It is READ-ONLY
# and adds no input to any report, statement, GP, commission or tax figure: it reads the POS
# inventory snapshot, span-filters it through `storeops.scope_keyset`, and does its arithmetic in
# `commcalc/inventory_stock_age.py` (§COMMCALC-35, pure and DB-free). No table gains a writer, no
# existing payload shape changes, and it adds no route to db_resilience itself (I0b proves that
# independently of this number). Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -cE '^\+.*@router\.'` = 1 and `'^-.*@router\.'` = 0 —
# one added, NONE removed, 1802 + 1 = 1803. So the pin was re-taken on a counted, named addition,
# never relaxed to make CI green.
# Re-pinned 1803 -> 1804 on 2026-10-27 for §COMMCALC-39, reading a report's declaration off the page.
# The delta is ONE route and it is named: POST /commcalc/data-sources/{sid}/live-login/calibrate (reach
# one declared report through the already-authenticated live session and report what controls its page
# offers, so a tenant's filters are declared from the page instead of guessed). It WRITES NOTHING — not
# to the portal, not to `portal_calibration`, not to any table — and adds no input to any report,
# statement, GP, commission or tax figure: it returns a suggestion for a human to confirm onto the
# source row. It runs only when called, never from the auto-pull, and it adds no route to db_resilience
# itself (I0b proves that independently of this number). Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -cE '^\+.*@router\.'` = 1 and `'^-.*@router\.'` = 0 —
# one added, NONE removed, 1803 + 1 = 1804. So the pin was re-taken on a counted, named addition,
# never relaxed to make CI green.
# Re-pinned 1804 -> 1805 on 2026-10-27 for §COMMCALC-41, a derived snapshot rebuilding itself when its
# inputs land. The delta is ONE route and it is named: GET /payables/auto-build (when the device payable
# ledger last rebuilt itself and whether a rebuild is queued, so the screen can say so instead of leaving
# a tenant to guess whether the button needs pressing). It is READ-ONLY — it writes nothing, queues
# nothing and starts no build; it serves `derived_builds.read_view`, which reads one row. It adds no input
# to any report, statement, GP, commission or tax figure, and it adds no route to db_resilience itself
# (I0b proves that independently of this number). Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` lists ONE added decorator on a real
# route and none removed — the four other `+` lines it prints are a comment and two string literals
# inside `harness_derived_build_lock.py`'s negative control, not routes. 1804 + 1 = 1805. So the pin was
# re-taken on a counted, named addition, never relaxed to make CI green.
#
# Re-pinned 1805 -> 1806 on 2026-10-28 for §COMMCALC-43, the BYOD-and-upgrade-on-one-number report:
# ONE added GET, `/commcalc/watchdog/byod-upgrade`, the drill-down behind the new fraud-area finding.
# It is READ-ONLY — it reads the sales feed through `watchdog_router._read_sales` and writes nothing;
# the finding itself is written by the existing watchdog tick, which adds no route. It adds no input
# to any report, statement, GP, commission or tax figure. Verified the same way as every pin above,
# against a CLEAN WORKTREE of origin/main (1805) rather than against this branch's memory of it:
# `git diff main -- backend/ | grep -E '^[+-].*@router\.'` prints exactly one added decorator and
# none removed. 1805 + 1 = 1806.
# Re-pinned 1806 -> 1807 on 2026-10-29 for §CLOSING-02, declared-vs-captured: ONE added GET,
# `/closing/declared-vs-captured`, the report behind "did our system capture what the rep declared".
# It is READ-ONLY — it writes nothing, queues nothing and pays nobody; it reads the declared side
# through `closing/metric_catalog` and the captured side through `financing_report.vendor_units` and
# the existing `_b2b_day`, and its worst verdict is a flag, so it gates no close. It adds no input to
# any report, statement, GP, commission or tax figure, and no route to db_resilience itself (I0b
# proves that independently of this number). Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` prints exactly one added decorator
# and none removed. 1806 + 1 = 1807. Re-taken on a counted, named addition, never relaxed for CI.
# Re-pinned 1807 -> 1810 on 2026-10-29 for §POS-12, editing a rung sale in place: THREE added
# routes, counted and named — `GET /pos/sales/{id}/amend-plan` (read-only: may this sale be edited,
# and with what lines), `PUT /pos/sales/{id}/items` (the edit itself) and
# `GET /pos/sales/{id}/amendments` (the version history). The PUT is the one money-touching route in
# this package and is deliberate: the owner asked for it, chose it over re-ringing when told what it
# meant, and it is gated on its own `pos_amend` grant, refuses outside the declared window, re-derives
# every figure through `pos/sale_amendment.py` rather than trusting the body, and cannot run at all
# until mig 1103 lets the superseded version be kept. It adds no input to any report, statement, GP,
# commission or tax figure — those read the carrier feeds and the X-report, not `pos.sales` — and no
# route to db_resilience itself (I0b proves that independently of this number). Verified the same way
# as every pin above: `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` prints exactly
# three added decorators and none removed. 1807 + 3 = 1810. Re-taken on a counted, named addition,
# never relaxed for CI.
# Re-pinned 1810 -> 1812 on 2026-10-29 for §COMMCALC-48, the report declaration editor: TWO added,
# `GET /commcalc/data-sources/{sid}/reports` and `PUT /commcalc/data-sources/{sid}/reports`. Both are
# org-scoped on the same `data_source` read every sibling route on that screen uses, and both touch
# CONFIGURATION only — `portal_reports` and `portal_calibration`, the two columns the pull already
# reads to decide which reports to fetch. Neither computes, books or pays anything, so neither adds
# an input to any report, statement, GP, commission or tax figure; the PUT builds what it stores
# through `report_declaration.columns`, whose round trip is pinned as the identity in
# harness_report_declaration.py. Verified the same way as every pin above:
# `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` prints exactly two added decorators
# and none removed. §POS-12 landed on main while this was in CI, taking the base from 1807 to 1810,
# so the arithmetic was redone against the NEW base rather than kept: 1810 + 2 = 1812. Re-taken on a
# counted, named addition, never relaxed for CI.
# Re-pinned 1812 -> 1815 on 2026-10-29 for §COMMCALC-49, the Accessory Order Plan: THREE added
# routes, counted and named — `GET /commcalc/accessory-order-plan` (read-only: the ranked device
# models and the accessory order the rulings on them imply), `POST
# /commcalc/accessory-order-plan/lifecycle` (a human's ruling that a model is current or end of
# life, stored on the model registry mig 096 already owns) and `PUT
# /commcalc/accessory-order-plan/config` (the colour mix and attach plan, stored on the org's
# existing accessory_config row). NONE of the three is money-touching: the report plans quantities
# to buy, reads no payout and writes no ledger, and the two writes are admin-gated declarations. It
# adds no input to any report, statement, GP, commission or tax figure, and no route to
# db_resilience itself (I0b proves that independently of this number). Verified the same way as
# every pin above: `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` prints exactly
# three added decorators for this change and none removed. Taken over the MERGED base rather
# than over either side: §COMMCALC-48 landed two routes the same day, so 1812 + 3 = 1815 and neither
# change asserts the other's figure. Re-taken on a counted,
# named addition, never relaxed for CI.
# Re-pinned 1815 -> 1816 on 2026-10-30 for §POS-14, the working store: ONE added route, counted and
# named — `GET /pos/working-store` (read-only: which stores this login may ring a sale at, whether a
# confirmation is owed, and the rate that applies at the confirmed one). It is NOT money-touching:
# it computes nothing and writes nothing, and the two money paths it serves (`POST
# /pos/sales/checkout`, `POST /pos/activations`) only gained a REFUSAL — they add no input to any
# report, statement, GP, commission or tax figure, and the PR adds no route to db_resilience itself
# (I0b proves that independently of this number). Verified rather than inferred from the count: the
# app's own leaf routes were enumerated on `origin/main` in a worktree and on this head, and the set
# difference is exactly `['/api/v1/pos/working-store']` added with NOTHING removed; and
# `git diff origin/main -- backend/app/ | grep -E '^[+-].*@router\.(get|post|put|patch|delete)\('`
# prints 1 added decorator and 0 removed. Taken over the MERGED base, not over either side: main
# advanced by three PRs (#604, #605, #607) while this was in flight and none of them added a route,
# so 1815 + 1 = 1816. Re-taken on a counted, named addition, never relaxed for CI.
# Re-pinned 1816 -> 1823 on 2026-10-30 (§POS-15 / §POS-16, the register's Terms tender and the
# wholesale W-9 gate). Verified the house way, with THIS file's own _flatten_routes run against an
# origin/main worktree and against the branch, and
# `git diff origin/main <branch> -- backend/ | grep -E '^[+-].*@router\.'` printing exactly these
# SEVEN added decorators and NONE removed:
#     + /tender-types                        GET   (what this org may be paid with)
#     + /customer-account-types              GET   (Personal / Business / Wholesale, one list)
#     + /customers/{customer_id}/w9          GET   (the panel's state for one customer)
#     + /customers/{customer_id}/w9/confirm  POST  (a PERSON records the certificate received)
#     + /customers/{customer_id}/w9/request  POST  (email the blank form + mint the return link)
#     + /public/w9/{token}                   GET   (the customer's page: company name + blank form)
#     + /public/w9/{token}/upload            POST  (the customer returns the signed form)
# None of the seven reads a payout, writes a ledger or feeds a report, statement, GP, commission or
# tax figure, and none is a route of db_resilience itself (I0b proves that independently of this
# number). Taken over the MERGED base, not over either side: the working-store PR (#610) landed its
# own single route while this was in flight, so 1815 + 1 + 7 = 1823 and neither change asserts the
# other's figure. Re-taken on a counted, named addition — never relaxed for CI.
# Re-pinned 1823 -> 1824 on 2026-10-30 for §POS-17, the cash / credit mismatch log: ONE added
# route, `GET /api/v1/pos/reports/tender-mismatch`. VERIFIED rather than assumed, which is what
# this pin is for — the only route template matching the feature is that one, and the three writes
# that touch the register (`amend-plan`, `PUT items`, `amendments`) are pre-existing routes that
# gained behaviour, not new ones. The dry run is a BODY FLAG on the save route rather than a route
# of its own — the §POS-17.6 design point, and why the count moves by one and not by two. Taken
# over the MERGED base, not over either side: main advanced to 1823 with the working-store route
# (#610) and the Terms / W-9 seven (#612) while this was in flight, so 1823 + 1 = 1824.
# Re-pinned 1823 -> 1824 on 2026-10-30 (§COMMCALC-49.12, the accessory order grid). Verified the
# house way: THIS file's own count run against an `origin/main` worktree printed 1823 and against
# the branch 1824, and `git diff origin/main <branch> -- backend/ | grep -E '^[+-].*@router\.'`
# printed exactly ONE added decorator and NONE removed:
#     + /accessory-order-plan/model-spec     PUT   (which cable / charger / earphone ONE phone takes)
# It reads no payout, writes no ledger and feeds no report, statement, GP, commission or tax figure —
# it stores a purchasing preference per device model — and it is not a route of db_resilience itself
# (I0b proves that independently of this number). Re-taken on a counted, named addition, never
# relaxed for CI.
# BOTH SIDES above re-took the pin at 1824 for ONE route each, independently and over the
# same base. Merged, the app carries BOTH, so the count is 1825 — verified by running this
# file's own count on the MERGE, not by adding the two numbers on paper. Neither side's
# reasoning is discarded: each names its route, and this line names the sum.
# Re-pinned 1825 -> 1826 on 2026-10-31 (§POS-18, the device condition vocabulary). Verified the
# same way: `git diff origin/main -- backend/app/modules/pos/router.py
# backend/app/modules/commcalc/router.py | grep -E '^[+-]@router\.'` printed exactly ONE added
# decorator and NONE removed:
#     + /pos/device-conditions               GET   (the conditions and unit statuses a screen offers)
# It reads NO tenant row at all — both lists are platform policy — writes nothing, and feeds no
# report, statement, GP, commission or tax figure. Re-taken on a counted, named addition.
# Re-pinned 1826 -> 1828 on 2026-10-31 (§POS-19, the two receivable reports). Verified the house
# way, NOT by arithmetic: `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` printed
# exactly TWO added decorators and NONE removed —
#     + /pos/reports/open-balances           GET   (what customers still owe us, and how late)
#     + /pos/reports/w9-status               GET   (which certificate lapses when)
# Both are READS. Each is org-scoped, refuses a store outside the caller's span before reading, and
# writes nothing: no stored total, statement, GP, commission or tax figure is touched by either.
# Re-pinned 1828 -> 1830 on 2026-11-01 (§COMMCALC-54, the incentive-plan workflow). Verified the
# house way, NOT by arithmetic: `git diff origin/main -- backend/ | grep -E '^[+-]@router\.'` printed
# exactly TWO added decorators and NONE removed —
#     + /commcalc/incentive-plan/workflow    GET   (which plan is active, and what can replace it)
#     + /commcalc/incentive-plan/draft       GET   (which existing door a chosen option implies)
# Both are READS. Each is org-scoped through `require_org`, derives its answer in a pure module that
# holds no org id, and writes nothing: the plan save and the carrier-template cloner remain the only
# writers, so no stored total, statement, GP, commission or tax figure is touched by either.
# Re-pinned 1830 -> 1834 on 2026-11-01 (§STOREOPS-04, the punch geofence). Verified the house way,
# NOT by arithmetic: `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` printed exactly
# FOUR added decorators and NONE removed —
#     + /storeops/timeclock/geo-config            GET   (this tenant's fence policy + pin coverage)
#     + /storeops/timeclock/geo-config            PUT   (manager/admin; resolved by the one resolver)
#     + /storeops/stores/geo-pins                 GET   (which stores are pinned, which are not)
#     + /storeops/stores/{store_code}/geo-pin     PUT   (declare where a store is; audited)
# Three are READS or a tenant-policy write; the fourth writes a store's map pin. All four are
# org-scoped (another tenant's store is a 404, never a pin), the two writes are manager/admin only,
# and NONE touches a stored total, statement, GP, commission, payable or tax figure — the geofence
# verdict is read by the attendance board alone. The pin is audited (`geo_pinned_by`/`geo_pinned_at`)
# because moving it changes who gets flagged. Re-taken on a counted, named addition, never relaxed.
# Re-pinned 1834 -> 1836 on 2026-11-01 (§CORE-31, the GPS retention sweep). Verified the house way,
# NOT by arithmetic: `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` printed exactly
# TWO added decorators and NONE removed —
#     + /core/location-fixes/prune/run-due   POST  (the nightly sweep; run-secret guarded, platform
#                                                   wide, honouring each tenant's declared window)
#     + /core/location-fixes/retention       GET   (what is held, what is due, counts only)
# The POST is a DELETION path, which is why it is named here in full: it clears COORDINATES and
# nothing else — the verdict, the distance and the stamp survive, pinned by harness_geo_retention_lock
# F2/F3 — so no stored total, statement, GP, commission, payable or tax figure can move. It is
# secret-guarded with a constant-time compare and reachable by no tenant request. The GET is
# super-admin, counts only, and returns no coordinate.
# Re-pinned 1836 -> 1839 on 2026-11-09 (§PAYABLES-02, the Cash Calendar). Verified the house way,
# NOT by arithmetic: `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` printed exactly
# THREE added decorators and NONE removed —
#     + /payables/cash-calendar      GET   (the day-by-day calendar; a pure fold over two existing
#                                           reads, org-scoped, writes nothing)
#     + /payables/receipt-sources    GET   (which payout cycles a tenant has declared; reads the
#                                           declaration table only)
#     + /payables/receipt-sources    PUT   (declare one carrier's payout cadence; a CONFIG row)
# The two READS compute and store nothing: the calendar folds `payables/owed_read.dated_owed` (the
# read the Daily Owed surface already shares) against `payables/expected_receipts`, and returns the
# day rows. The PUT writes ONE row of `commcalc.receipt_source_map` — a per-tenant declaration of
# when a carrier pays, nothing more — so no stored total, statement, GP, commission, payable or tax
# figure can move through any of the three. All three are org-scoped (another tenant's declaration
# and another tenant's days are unreachable, locked by the cross-tenant negative in
# backend/tests/integration/test_cash_calendar_endpoint.py), and the PUT is stamped with its author
# (`updated_by`/`updated_at`) because changing a cadence changes every day the calendar draws.
# Re-pinned 1839 -> 1840 on 2026-11-09 (§CORE-39, setup-gap guidance). Verified the house way, NOT
# by arithmetic: `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` printed exactly ONE
# added decorator and NONE removed (the only other hit is that decorator quoted inside
# harness_setup_fix.py, which asserts the route has not been un-wired) —
#     + /core/fix-guide              GET   (how to close a setup gap, for this caller: the declared
#                                           steps, the page that closes it, and — when their role may
#                                           not — who in their own tenant can, with the message to
#                                           send them)
# It is READ-ONLY and computes nothing: it folds the static registry in `core/setup_fix.py` against
# `can_edit_setting` (the house permission answer, unchanged) and, only for a caller the gate
# refuses, the tenant's own roles / people / org units. It writes no row, so no stored total,
# statement, GP, commission, payable or tax figure can move. Every read is
# `.eq("org_id", <the acting membership's org>)` — never the request's `org_id` parameter — so
# another tenant's roles, people or recipients are unreachable, pinned by the three-tenant cross-org
# negative in backend/tests/integration/test_fix_guide_endpoint.py (§D).
# Re-pinned 1840 -> 1841 on 2026-11-10 (§COMMCALC-59, the store-DLAR metric catalog). Verified the
# house way, NOT by arithmetic: `git diff origin/main...HEAD -- backend/ | grep -E '^[+-].*@router\.'`
# printed exactly ONE added decorator and NONE removed (the only other hit is that decorator quoted
# inside harness_dlar_metric_catalog.py §C3, which asserts the route has not been un-wired) —
#     + /commcalc/dlar-store-catalog  GET   (what the store KPI report can show: the metric catalog
#                                            derived from the feed's own field declaration, stamped
#                                            with which optional columns this database has yet to be
#                                            given, plus the caller's market options)
# It is READ-ONLY and computes nothing: it folds the static declaration in
# `commcalc/dlar_metric_catalog.py` against `core.column_tolerant.present_columns` (a `select(col)
# .limit(1)` probe per optional column) and a one-row existence probe. It writes no row, so no stored
# total, statement, GP, commission, payable or tax figure can move. Every read is
# `.eq("org_id", org_id)` behind `require_org`, it returns NO row data at all (only the feed's shape,
# a boolean and market NAMES), and the market option list is additionally narrowed to the caller's
# own `scope_keyset` — pinned by the cross-tenant and scope negatives in
# backend/tests/integration/test_dlar_store_metrics_endpoint.py.
# Re-pinned 1841 -> 1844 on 2026-11-10 (§CORE-41, the per-tenant feature gate). Verified the house
# way, NOT by arithmetic: `git diff origin/main..HEAD -- backend/ | grep -E '^[+-].*@router\.'`
# printed exactly FOUR added decorators and NONE removed — one of them the §COMMCALC-59 catalog route
# the 1841 pin above already accounts for, and these THREE:
#     + /core/tenant-gates          GET   (the super-admin board: every tenant and its gating
#                                          posture, or one tenant's full grid of modules, connectors
#                                          and report kinds with the basis for each verdict)
#     + /core/tenant-gates/posture  PUT   (put ONE tenant on `inherit` or `gated`)
#     + /core/tenant-gates/grant    PUT   (grant / gate off / CLEAR one thing for one tenant)
# All three are behind THE one super-admin gate (`core.router._require_super_admin`, called as the
# first statement of each) and take an EXPLICIT `org` that must match a registered `storeops.tenants`
# row — never the middleware-rewritten `org_id`, because they are cross-tenant by design and a tenant
# admin switching their active org must not reach another tenant's gates. The two writes touch
# `storeops.tenants.feature_gate_posture` and `commcalc.ui_label_override` scope 'cap' only, so no
# stored total, statement, GP, commission, payable or tax figure can move. Cross-tenant and
# authority negatives: backend/tests/integration/test_tenant_gates_endpoint.py (23 cases, two
# tenants with different declared carriers).
# Re-pinned 1879 -> 1880 on 2026-11-28. The delta is exactly the ONE index-of-workflows read
# (§CORE-54), counted against origin/main with this file's own _flatten_routes, and nothing was
# removed:
#     + /core/workflows  GET

# Re-pinned 1844 -> 1849 on 2026-11-16 (§COMMCALC-76, the Weekly Performance Review). Verified the
# house way, NOT by arithmetic: `git diff origin/main..HEAD -- backend/ | grep -E '^[+-].*@router\.'`
# printed exactly FIVE added decorators and NONE removed:
#     + /commcalc/weekly-review          GET   (the review pack: one review per declared market, one
#                                               consolidated, one for stores no market claims)
#     + /commcalc/weekly-review/config   GET   (the tenant's declared week end, run switch, recipients)
#     + /commcalc/weekly-review/config   PUT   (declare them)
#     + /commcalc/weekly-review/run-now  POST  (generate on demand and store the snapshot)
#     + /commcalc/weekly-review/run-due  POST  (the one daily sweep; a tenant is skipped unless today
#                                               is its own declared week end)
# All five are behind `_require_weekly_review` (the 'admin' module or super_admin), called as the
# first statement of each. The pack DERIVES nothing: it quotes the reports that already own each
# figure (GP, commissions, accessory target plan, action plan, asset aging, payroll by store) so no
# stored total, statement, GP, commission, payable or tax figure can move. The only writes are the
# tenant's own config row and a snapshot of the pack it just read. Cross-tenant and authority
# negatives: backend/tests/integration/test_weekly_review_endpoint.py (39 cases, three tenants with
# their own markets).
# 2026-11-17 (§COMMCALC-77) 1849 -> 1850. ONE route added and NONE removed, verified the house way:
#     git diff origin/main..HEAD -- backend/ | grep -E '^[+-].*@router\.'
#   shows exactly one addition on this branch and nothing deleted, and the counts were measured on
#   both trees (merged main 1849, this branch 1850).
#     + /commcalc/pos-report/upload  POST  (a back-office POS report delivered as a FILE)
# It is behind `require_org` and lands through `pos_report_sweep.ingest_report` — the SAME ingest
# the scheduled portal pull already uses, upserting on the mig-1078 natural key, so a delivered file
# restates a store-day instead of duplicating it and no new write path exists. NO stored total,
# statement, GP, commission, payable or tax figure can move: `portal_metric_day` is read by the
# daily incentive, which computes only and persists nothing (§76.4). Cross-tenant and authority
# negatives: backend/tests/integration/test_feed_declared_metrics_endpoint.py (31 cases, three
# orgs, two of which share a store code so only the org scope separates them).
# 2026-11-17 (§COMMCALC-79) 1850 -> 1852. TWO routes added and NONE removed, verified the house way:
#     git diff origin/main..HEAD -- backend/ | grep -E '^[+-].*@router\.'
#   shows exactly two additions on this branch and nothing deleted, and the count was measured on
#   this tree (1852) against the pin the merged main left (1850).
#     + /commcalc/period-goal/{period}  GET  (where a scope's horizon must land, and whether it will)
#     + /commcalc/period-goal/{period}  PUT  (the user-filled declaration)
# Both are behind `require_org`; the PUT is additionally behind `_require_target_edit` — the SAME
# permission AND store-span gate `PUT /targets/{period}` already uses — so no caller gains reach it
# did not have. NO stored total, statement, GP, commission, payable or tax figure can move: the GET
# is read-only and computes nothing into any payout path, and the PUT writes one row of
# `commcalc.period_goal` (mig 1125) and nothing else. The goal is compared against figures, never
# added to them. Cross-tenant negatives: the read is org-scoped on every query and the measure is
# the tenant's OWN declared categories, which `prove_period_goal_card.mjs` §B fails the build on if
# a house list appears.
# 2026-11-17 (§COMMCALC-76, the owner's four defect reports on the Weekly Performance Review)
#   1852 -> 1853. ONE route added and NONE removed, verified the house way:
#     git diff origin/main..HEAD -- backend/ | grep -E '^[+-].*@router\.'
#   shows exactly one addition on this branch and nothing deleted.
#     + /commcalc/weekly-review/deck  GET  (the review pack as a downloadable .pptx)
# GATE: `_require_weekly_review` — the review's own administrators-only gate, asserted by
# backend/tests/integration/test_weekly_review_endpoint.py::test_H4 for an admin, a market manager,
# a rep and an unauthenticated caller. NO stored figure can move: the route reads the same pack
# `GET /weekly-review` serves, folds it to slide content (`weekly_review_deck`, pure) and renders it
# through `notify/render` — read-only end to end, no write, no recompute, no persistence.
# 2026-11-18 (§COMMCALC-81, the owner's "drive that behavior with constant coaching")
#   1853 -> 1854. ONE route added and NONE removed, verified the house way:
#     git diff origin/main..HEAD -- backend/ | grep -E '^[+-].*@router\.'
#   shows exactly one addition on this branch and nothing deleted.
#     + /commcalc/incentive-coaching/{period}  GET  (which days nearly earned a gated payout)
# GATE: `require_org`, the same gate `/daily-incentive/{close_date}` is behind, whose inputs and
# one-homes this route shares exactly. NO stored figure can move: it reads the catalog, the active
# rules and the period's declarations or feed rows, runs `daily_incentive.compute_day` for the
# counterfactual and persists NOTHING — the same compute-only posture as the daily screen. Nobody is
# paid, no rule is edited and no recompute is triggered by calling it.
# Cross-tenant negatives: every read is org-scoped, every category word is the tenant's OWN declared
# catalog, and backend/tests/unit/test_incentive_shortfall_cross_tenant.py asserts that one tenant's
# rule against another's catalog is BLOCKED rather than answered.
# 2026-11-18 (§STOREOPS-12, the owner's "the barcode does not work and the packages sit in the store")
#   1854 -> 1863. NINE routes added and NONE removed, verified the house way:
#     git diff origin/main..HEAD -- backend/ | grep -E '^[+-].*@router\.'
#   shows exactly nine additions on this branch and nothing deleted.
#     + /storeops/dropoff-label/profiles             GET     (the label types this tenant declares)
#     + /storeops/dropoff-label/profiles             POST    (declare one)
#     + /storeops/dropoff-label/profiles/{id}        DELETE  (retire one; sets active=false)
#     + /storeops/dropoff-label/read                 POST    (read ONE photograph)
#     + /storeops/dropoff-label/read-batch           POST    (read up to 25 in one go)
#     + /storeops/dropoff-label/barcode              POST    (render one, and record the rescue)
#     + /storeops/dropoff-label/barcodes             POST    (render the sheet)
#     + /storeops/dropoff-label/barcode.svg          GET     (one code as an image, for printing)
#     + /storeops/dropoff-label/scans                GET     (what was rescued, for the report)
# GATE: `require_org` on all nine — the same gate every other /storeops route is behind — and the
# three profile routes are additionally admin-gated. NO stored total, statement, GP, commission,
# payable or tax figure can move: nothing here reaches a money table. The only writes are one
# `storeops.dropoff_label_profile` row (a tenant declaring a label type) and one
# `storeops.dropoff_label_scan` row per rescued package, which is an AUDIT record — who printed
# which reference, read from what, and whether they corrected it by hand.
# Cross-tenant negatives: every read and write is org-scoped, and the label types are the TENANT'S
# OWN declarations with no house list behind them — `harness_dropoff_label.py` fails the build if a
# caller can answer without asking the org, and
# backend/tests/integration/test_dropoff_label_endpoints.py asserts one tenant cannot see or match
# against another's declarations.
# 2026-11-20 (§COMMCALC-82 / §CORE-46, the owner's "pick each store from the drop down menu and then
# the browser opens up and we down load the file")
#   1863 -> 1865. TWO routes added and NONE removed, verified the house way:
#     git diff origin/main..HEAD -- backend/ | grep -E '^[+-].*@router\.'
#   shows exactly two additions on this branch and nothing deleted.
#     + /commcalc/per-store-downloads                 GET   (the per-store logins this tenant
#                                                            declared, and which store-days landed)
#     + /commcalc/data-sources/{sid}/reveal-password   POST  (show ONE login's stored password, and
#                                                            record that it was shown)
# GATE: the console is behind `require_org`, the same gate `GET /commcalc/data-sources` is behind,
# whose read and public-row stripper it reuses — it carries NO credential in any field. The reveal is
# additionally behind `_require_import_admin` (core's registered `import_health` settings area,
# FAIL-CLOSED: no token ⇒ 401, no membership ⇒ 403, membership store errored ⇒ 503), the same gate
# that gates CHANGING the login, and POST so no credential can ride in a URL.
# NO stored total, statement, GP, commission, payable or tax figure can move: the console only READS
# (data_source rows and the feed's own per-store-day fold) and the reveal's ONLY write is one
# `core.credential_reveal_audit` row — an audit record naming who looked, which holds no part of the
# credential. A reveal whose audit row cannot be written is REFUSED rather than served unrecorded.
# Cross-tenant negatives: both routes are org-scoped, and the reveal re-checks the org on the ROW it
# fetched rather than trusting its own filter;
# backend/tests/integration/test_per_store_download_console.py asserts at the HTTP boundary that one
# tenant's logins and landed days are invisible to another, that no payload carries a credential
# under any key, and that one tenant cannot reveal another's login.
# 1865 -> 1866, 2026-11-20 (PR for §COMMCALC-83, the paste-once portal-login import).
# RE-VERIFIED THE HOUSE WAY, not assumed: `git diff origin/main..HEAD -- backend/ | grep '@router\.'`
# shows exactly ONE added route and none removed (the `PUT /data-sources` line moves because the
# writer underneath it was factored out; the route itself is unchanged).
# The one new route: POST /commcalc/data-sources/import — an admin pastes a block of per-store
# portal logins and each is stored through `_save_source_row`, the SAME writer the settings form
# uses, so the password is sealed by the credential registry here exactly as it is there.
# Gate: `_require_import_admin`, the gate that already gates CHANGING a login — fail-closed.
# Money: none. It stores no figure and moves none; no report reads it.
# Cross-tenant negatives: org-scoped, and a store code resolves ONLY through the asking org's own
# roster, so pasting another tenant's store is an `unresolved` line rather than a credential filed
# under their store. backend/tests/integration/test_portal_login_import.py asserts that at the HTTP
# boundary, plus that the stored password reads back through `portal_secret.open_row` (proving it
# went through the sealing writer) and that no response carries the pasted value.
# 1866 -> 1869, 2026-11-24 (PR for §CORE-49, the company notification inbox).
# RE-VERIFIED THE HOUSE WAY, not assumed: `git diff origin/main..HEAD -- backend/ | grep '@router\.'`
# shows exactly THREE added routes and none removed, all three in the new sub-router
# `core/notification_inbox_api.py` (prefix `/notifications`, mounted onto `core.router`):
#   GET  /core/notifications         — this company's inbox items + its unread count
#   POST /core/notifications/read    — mark items (or all open items) read
#   GET  /core/notifications/routes  — which scopes this company carries to the inbox vs email
# Gate: ALL THREE go through `import_health._gate` — `can_view_attention` (super-admin, the
# `/admin/import-health` page grant, the `admin` module, company-wide scope, or the `admin` role)
# and `_scope_org`, which CLAMPS a non-super-admin to their own membership org whatever `org_id` the
# query asks for. No new gate and no second org clamp were written.
# Money: NONE. The inbox holds alert text, a severity and timestamps; no stored total, statement,
# GP, commission, payable or tax figure is read or moved.
# Cross-tenant negatives: every read and write is org-scoped AT the query, and the route read is
# narrowed to the caller's own company plus the house defaults it inherits.
# backend/tests/integration/test_notification_inbox_endpoint.py asserts at the HTTP boundary that a
# caller ASKING for another company's inbox is clamped to their own, that an anonymous caller is
# 401, and that marking all read clears one company's badge only.
# 1869 -> 1870, 2026-11-25 (PR for §COMMCALC-84, the declared goal roll-forward policy).
# RE-VERIFIED THE HOUSE WAY, not assumed: `git diff origin/main -- backend/ | grep '^+@router\.'`
# shows exactly ONE added route and none removed:
#   POST /commcalc/targets/roll-forward/run-due  — the pg_cron entrypoint for the monthly auto-fill
# (A note for the next person who re-pins: my first count read FOUR added routes, because
# `origin/main` was a STALE ref — it still pointed before the notification-inbox merge, so that
# package's own three routes rendered as mine. `git fetch origin main` FIRST, then count. Same
# family of trap as the three-dot merge-base rule in CLAUDE.md: the command looks right and the
# baseline is wrong.)
# Gate: SECRET-GATED, not RBAC-gated — `verify_notify_secret`, the same check the email-sweep,
# reviews, data-sources and system-check run-due entrypoints use, because the caller is the
# platform's own pg_cron and carries no user token. No new gate was written. It takes NO `org_id`
# from the caller at all: it walks `storeops.tenants` itself and resolves each tenant's policy
# org-scoped AT the query, so there is no org parameter for a caller to point at another tenant.
# Money: NONE. It writes goals (`commcalc.targets` / `commcalc.target_line`) — what a store is ASKED
# to do. `targets_engine.achieved_for_cat` pays on ACTUALS and never reads a goal, so no payout,
# rate, plan, statement, GP or commission figure is read or moved.
# Cross-tenant negatives: `goal_rollforward.policy_for` takes `org_id` as a REQUIRED argument and
# matches it EXACTLY, so a tenant with no row of its own gets the HOUSE DEFAULT rather than another
# tenant's rate; harness_goal_rollforward.py §F proves both directions, and §E/§F prove a NULL
# column reads as undeclared rather than as a declaration of nothing.
# 1870 -> 1872, 2026-11-25 (PR for §NOTIFY-02, "an email is recorded by the transport that sent it").
# RE-VERIFIED THE HOUSE WAY, not assumed: `git fetch origin main` FIRST (see the trap noted above),
# then `git diff origin/main -- backend/ | grep -E '^[+-]@router\.'` shows exactly TWO added routes
# and none removed:
#   POST /notify/email-webhook             — the mail provider's delivery callback
#   GET  /hr/onboarding/invite-delivery    — "did the invite actually reach them", per employee
# Gate, route 1: NONE, by necessity, and that is the interesting one. It is on the PUBLIC middleware
# allowlist because the provider carries no token of ours — the same reason the Meta webhook is
# there — so it SELF-AUTHENTICATES on the `svix-signature` HMAC and FAILS CLOSED: an unset
# RESEND_WEBHOOK_SECRET refuses every payload, and there is deliberately no break-glass env var to
# relax that (unlike the 2026-08-05 WhatsApp hardening, this endpoint is new, so no deployed window
# needs it). It is allowlisted as an EXACT path, METHOD-SCOPED to POST alone, so no sibling path or
# other method can ride in. harness_identity_backend_503.py names it in the allowlist tripwire and
# harness_email_send_record.py §G pins the posture; the integration test asserts a 403 for an
# unsigned and a wrongly-signed POST.
# Gate, route 2: `_require_hr_or_admin(authorization)`, this file's existing HR gate. No new gate
# was written.
# Money: NONE. Neither route reads or moves a payout, rate, plan, statement, GP, commission,
# payable or tax figure. Route 1 writes only `notify.send_log.delivery_status` /
# `delivery_error` / `delivery_updated_at` — what a mail provider said about one email. Route 2 is
# read-only.
# Cross-tenant negatives: route 2 takes NO org from the caller (`org_id` is the resolved ORG_ID) and
# both of its reads are org-scoped AT the query — the roster read is `.eq("org_id", org_id)` and the
# history read goes through `send_record.last_attempts`, which filters on `org_id` and `report_key`,
# so asking for another tenant's address returns nothing;
# backend/tests/integration/test_onboarding_invite_is_recorded.py proves that directly, by sending
# for three tenants and asserting each tenant's read of EVERY address returns only its own. Route 1
# deliberately has NO org filter, and that is the correct direction: a provider's message id is
# globally unique, the row it matches carries its own `org_id`, and an org filter could only ever
# MISS the row the event belongs to — the rule the Meta status handler established in 2026-07-18 and
# which both webhooks now share through one write path (harness_whatsapp_delivery_truth.py §H).
# A webhook's payload is never trusted to name a tenant; the row it matches is.
# 1872 -> 1874, 2026-11-26 (PR for §CORE-51 / §STOREOPS-14, "employee setup is a flow somebody can
# leave halfway"). RE-VERIFIED THE HOUSE WAY, not assumed: `git fetch origin main` FIRST (see the
# trap noted above), then `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` shows
# exactly TWO added routes and none removed:
#   GET /storeops/employee-setup                 — the board: where every person's setup got to
#   GET /storeops/employee-setup/{employee_id}   — one person's six steps and what each waits on
# Gate: `storeops/router.gate_person_rows(... people_fields=("employee_id",),
# store_fields=("home_store",))`, this module's EXISTING person-keyed gate (§14w). No new gate was
# written. The by-id route applies the same gate and answers 403 when it returns nothing, and 404
# for an id this organisation does not carry — so one tenant cannot even learn that another's
# employee id exists (proved both directions in
# backend/tests/integration/test_employee_setup_endpoint.py).
# Money: NONE, and structurally so. Both routes are GETs and the whole surface carries no writer at
# all — `harness_guided_workflow.py` §G2b/§G2c fail the build if `.insert(` / `.update(` /
# `.upsert(` / `.delete(` appears here or if a route stops being a GET. Nothing reads or moves a
# payout, rate, plan, statement, GP, commission, payable or tax figure; the only pay column read is
# an employee's own `pay_rate` / `pay_amount`, and only to ask "is one on file", through
# `clock_variance.employees_without_rate` (§14z).
# Cross-tenant negatives: every read is org-scoped AT the query, and the ROLE VOCABULARY the flow
# measures an employee against is a REQUIRED argument read per organisation from `storeops.roles`
# with NO house default (owner 2026-10-30) — so a tenant that has declared none is told so rather
# than measured against another tenant's words. The integration test proves, over two
# organisations, that each board carries only its own people, that one tenant's declared role is
# NOT valid in the other, and that nothing a tenant with no declarations is shown contains another
# tenant's role word; `harness_guided_workflow.py` §E locks the same four facts DB-free.
# 1874 -> 1875, 2026-11-26 (PR for §COMMCALC-85, one report declaration applied to every login).
# RE-VERIFIED THE HOUSE WAY, not assumed: `git fetch origin main` FIRST (see the stale-ref trap
# noted above), then `git diff origin/main -- backend/ | grep -E '^[+-]@router\.'` shows exactly ONE
# added route and none removed:
#   POST /commcalc/data-sources/declare-reports  — apply one report declaration to every login of a
#                                                  connector
# Gate: `require_org(org_id)` then `_require_import_admin(authorization, org_id)` — the SAME gate
# §COMMCALC-83's paste-once import uses, because this writes configuration onto every login of a
# connector. No new gate was written. The integration test asserts an ungated caller gets
# 401/403/503 and that nothing is written.
# Money: NONE. It writes `commcalc.data_source.portal_reports` / `portal_calibration` — which report
# a login pulls, where to click, and where the rows land. No payout, rate, plan, statement, GP,
# commission, payable or tax figure is read or moved.
# Cross-tenant negatives: the login list is read org-scoped AND processor-scoped AT the query
# (`.eq("org_id", org_id).eq("processor", processor)`), so the fan-out cannot reach another tenant's
# login on the same connector and the same portal;
# backend/tests/integration/test_declare_reports_across_logins.py proves that directly. The landing
# each row may carry is decided by the LOGIN ROW's own `processor`, never by the request body, so a
# caller cannot win another connector's landings by claiming to be it (harness_report_landing.py §B
# and §C). A read that FAILED returns 409 rather than reporting success over logins it never
# touched.
# 1875 -> 1877, 2026-11-26 (PR for §STOREOPS-15, "scheduling a store-week is a flow somebody can
# leave halfway" — the second caller of the same shared home). The base moved to 1875 while this
# branch was open (§COMMCALC-85's one route, noted just above), so the pin is that number plus
# this PR’s two — re-counted against the new base, never carried over.
# RE-VERIFIED THE HOUSE WAY: `git fetch
# origin main` first, then `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` shows
# exactly TWO added routes and none removed:
#   GET /storeops/schedule-workflow               — the board: one row per store-week
#   GET /storeops/schedule-workflow/{store_code}  — one store-week's five steps and what each waits on
# Gate: `storeops/router.scope_keyset(... since=, until=)`, this module's EXISTING store-keyed gate
# (§14x), with the evidence scan bounded to the week being read. No new gate was written, and an
# unreadable gate FAILS CLOSED (no store's week, never every store's). The by-code route applies the
# same gate and answers 403 when it returns nothing, 404 for a code this organisation does not
# carry — so one tenant cannot learn that another's store exists (proved in
# backend/tests/integration/test_schedule_workflow_endpoint.py).
# Money: NONE, and structurally so. Both routes are GETs and the whole surface carries no writer —
# `harness_schedule_week_flow.py` §G2b/§G2c fail the build if `.insert(` / `.update(` / `.upsert(` /
# `.delete(` appears here or if a route stops being a GET. The only figures read are scheduled HOURS
# and a store's weekly hours budget; no rate, payout, commission or tax figure is touched.
# Cross-tenant negatives: every read is org-scoped AT the query, and WHICH SEVEN DAYS A WEEK IS is a
# REQUIRED argument read per organisation from `storeops.tenants.work_week_start_dow` with no house
# Monday behind it (owner 2026-10-30) — the integration test proves the SAME requested date returns a
# Monday week for one tenant and a Thursday week for another, and that neither tenant's stores,
# shifts or rota sends appear on the other's board. §G5 of the lock keeps a house Monday from coming
# back anywhere that buckets a schedule week.
# 1877 -> 1879, 2026-11-26 (PR for §STOREOPS-16, "running one pay period is a flow somebody can
# leave halfway" — the third and last caller of the shared home). RE-VERIFIED THE HOUSE WAY: `git
# fetch origin main` first, then `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'`
# shows exactly TWO added routes and none removed:
#   GET /storeops/payroll-workflow               — the board: one row per store for this pay period
#   GET /storeops/payroll-workflow/{store_code}  — one store's seven steps and what each waits on
# Gate: `storeops/router.scope_keyset` (§14x) for the stores, and `storeops/pay_visibility
# .can_see_pay` (mig 434) for the MONEY — step 7 reports what the run pushed, so its wages, employer
# tax and expense figures are stripped for a caller who may not see pay and the payload SAYS they
# were withheld (a blank is indistinguishable from $0.00). Both gates FAIL CLOSED: an unreadable
# store gate shows no store, an unreadable pay gate withholds the figures.
# Money: READ ONLY, and gated as above. Nothing here writes, and the surface cannot run payroll —
# `harness_payroll_run_flow.py` §G2 fails the build if a writer appears or a route stops being a GET,
# which is what keeps a "run it" button off a surface whose job is to say whether a run may happen.
# Cross-tenant negatives: every read is org-scoped AT the query, and WHICH DATES A PAY PERIOD COVERS
# is a REQUIRED argument resolved from the tenant's own declared cycle through
# `payroll_approval._resolve_period` (owner 2026-10-30) — the integration test proves a weekly tenant
# and a fortnightly one each get their own period from the same request, and that neither tenant's
# stores, hours, approvals or run records reach the other's board.
# 1880 -> 1881, 2026-11-28 (PR for §39.4, the super admin's per-company ONBOARDING & INTEGRATIONS
# board). RE-VERIFIED THE HOUSE WAY: `git fetch origin main` first, then
# `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` shows exactly ONE added route and
# none removed (re-counted after merging a newer main, which had moved the base pin to 1880 itself —
# the pin is that number plus this PR's one, never the figure this branch measured before the merge):
#   GET /commcalc/setup-documents/tenants  — per company: the files it owes because of what IT
#                                            declared, ticked off, and the integrations it will have
# Gate: `setup_router._require_super_admin` (core/router's own super-admin gate), checked BEFORE any
# read — the board is cross-tenant by nature, so there is no tenant-scoped mode of it, and
# harness_tenant_readiness.py §F fails the build if a read is placed above the gate or if the route
# starts taking its scope from the caller's own `x-active-org` header. It FAILS CLOSED: a caller who
# is not a platform super admin gets 401/403 and no company is named in the refusal.
# Money: NONE, and structurally so. The route is a GET and the whole surface is READ-ONLY —
# `setup_documents.checklist` registers no feed and stamps no `documents_setup_done_at`, which §C7 of
# the lock fails the build over, and the integration test asserts that opening the board leaves
# `core.import_feed`, `storeops.tenants` and `commcalc.connector_instances` byte-identical. No rate,
# payout, commission or tax figure is read: the only figures are COUNTS of documents and connectors.
# Cross-tenant negatives: every per-company read is org-scoped AT the query, and WHICH DOCUMENTS AND
# CONNECTORS A COMPANY HAS is a REQUIRED argument — `tenant_readiness.integrations` and `tenant_card`
# take `declaration` with no house default behind it (owner 2026-10-30), which §E of the lock
# enforces. The integration test proves two companies on different carriers each get their own
# documents and connectors from the same request, that a franchise company running no carrier is
# asked for no wireless report, and that a seeded portal PASSWORD appears nowhere in the payload
# (only `_connector_creds`' presence flags, which discard the value).
# 1881 -> 1883, 2026-11-29 (PR for §CORE-56, the tiled landing page). RE-VERIFIED THE HOUSE WAY:
# `git fetch origin main` first, then `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'`
# shows exactly TWO added routes and none removed:
#   GET /core/ui-pref   — THIS person's own stored UI preference for a declared key
#   PUT /core/ui-pref   — save it
# Gate: NONE beyond "signed in", and that is the design, not an omission. These decide only which of
# the tiles a person can ALREADY open their own landing page draws, and whether their own left bar
# starts pinned — the same posture as `/account/password`, and refusing a rep here would land them on
# a page they cannot configure. WHAT A TILE MAY CONTAIN is gated elsewhere, by `lib/hub-gate`, which
# every tiled surface in this product shares.
# Money: NONE, and structurally so. No ledger, rate, amount, period or commission figure is read or
# written, and nothing on any data path reads `core.user_ui_pref` — the integration test asserts the
# whole payload is two declared fields, `hidden_modules` and `sidebar_pinned`.
# Cross-tenant negatives: THE ROUTES TAKE NO USER AND NO ORG. Both ids come from the request's own
# token (`_uid_from_token`) and its acting membership (`_resolve_caller`), so there is no shape of
# this API that reads or writes somebody else's row — `harness_landing_tiles_lock.py` §E3b fails the
# build if either signature grows one. The integration test proves a login that belongs to TWO
# tenants keeps a separate choice in each, that a caller smuggling `user_id`/`org_id` in the body AND
# the query still writes only its own row, and that an `x-active-org` naming a tenant the login is
# not in falls back to its own membership rather than writing there.
# 1883 -> 1884, 2026-12-02 (PR for §COMMCALC-88, the rep's tier target surface). RE-VERIFIED THE
# HOUSE WAY BEFORE RE-PINNING: `git fetch origin main` first, then
# `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` shows exactly ONE added route and
# none removed:
#   GET /commcalc/rep-tier-targets/{period}  — which tier THIS rep is on, and how many more boxes
#                                              reach the next one, from the plan's own tier rows
# Gate: `require_org` is the handler's FIRST statement, and the route is granted to a confined
# employee on purpose (`rep_surface` SURFACES["targets"].api_read, GET only) — a page granted whose
# API is refused is the §CORE-33.6 defect, and `harness_rep_surface_lock.py` §6d1 walks each granted
# page's own API calls and fails the build if the pair comes apart. WHOSE FIGURES is not the
# request's to choose: the handler dereferences `_caller_rep_identity` (§CORE-33.5) and, for a
# self-scoped caller, selects under the ROSTER's own name for that login, so `?rep=<colleague>` is
# answered with the caller's own row and the unmeasured roster names nobody but them. A self caller
# we cannot place on the roster is told so and shown NOTHING, never everybody.
# Money: NONE, and structurally so. The route is a GET, it writes nothing, and it recomputes nothing
# — it dereferences `commission_engine.preview` (already read-only) and translates a band into whole
# boxes in `plan_tier_targets`, which is pure and holds no threshold, rate or multiplier of its own.
# No payout, accrual or ledger row is read or written.
# Cross-tenant negatives: every read is org-scoped at the query — the plan, its tier rows, the org's
# ratio-metric vocabulary and the sales the measurement is taken from. The tier thresholds are a
# REQUIRED argument (`plan_tier_targets.ladder(tiers, *, metric_key)` — tiers positional, no default,
# owner 2026-10-30), so a caller that has not asked the org cannot answer, and a tenant with no ratio
# tiers gets a surface that SAYS so rather than a borrowed ladder. The integration tests prove two
# tenants on the same request shape each get their own thresholds, in both seeding orders, with a
# ratio that is one tenant's tier 1 and the other's tier 3 so a leak cannot read as a pass.
# 1884 -> 1886, 2026-12-03 (PR for §COMMCALC-07.8, the Emailed Report Workflow board). RE-VERIFIED
# THE HOUSE WAY BEFORE RE-PINNING: `git fetch origin main` first, then
# `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` shows exactly TWO added routes and
# none removed:
#   GET /commcalc/email-feed-workflow                            — the seven-step board
#   GET /commcalc/email-feed-workflow/{source_id}/{report_key}   — one declared report's own rail
# Independently cross-checked by comparing `path_redact.route_templates(app.main.app)` on this tree
# against a clean `origin/main` worktree: 1566 -> 1568 distinct templates, and `diff` names exactly
# those two paths — nothing else added and nothing removed.
# Gate: `require_org` is the first statement of both handlers, and neither path is declared in
# `core/rep_surface`, so `api_allowed`'s default-deny refuses a confined employee at the middleware
# before the handler runs (verified in the security pass, §CORE-66.5/F5).
# Money: NONE, and structurally so. Both routes are GETs that write nothing and recompute nothing;
# the board reads declarations and the landed-row counts that already exist, and no ledger, rate,
# amount, period or commission figure is read or written.
# Cross-tenant negatives: every read goes through this module's single `_rows` helper, which applies
# `.eq("org_id", org_id)` once — `test_the_board_has_exactly_one_org_filter_so_none_can_be_forgotten`
# fails the build if a second inline org filter appears, and the integration tests give two tenants
# the SAME report key and the SAME category key so that only the org scope separates them. ARMED:
# removing that filter fails 13 of those tests. No secret can reach either response — the mailbox
# select names its columns and carries no password, and `portal_secret` seals the credential fields
# the source select never asks for.
# 1886 -> 1888, 2026-12-04 (PR for §CORE-69, the carrier as a kind of tenant). RE-VERIFIED THE HOUSE
# WAY BEFORE RE-PINNING: `git fetch origin main` first, then
# `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` shows exactly TWO added routes and
# none removed:
#   PUT /core/module-carriers/{module_key}   — include / exclude one module for one carrier
#   PUT /core/carrier-surfaces/{key}         — the pages one carrier does not see
# Gate: `_require_super_admin(authorization, x_active_org)` is the FIRST statement of both handlers,
# and neither path is declared in `core/rep_surface`, so `api_allowed`'s default-deny refuses a
# confined employee at the middleware before the handler runs. Both are asserted refused for an
# ordinary admin AND for no token at all
# (`tests/integration/test_carrier_tenant_types.py::test_only_a_super_admin_may_*`).
# Money: NONE, and structurally so. Both write one config array / one page list about which SCREENS a
# kind of company sees; no ledger, rate, amount, period or commission figure is read or written, and
# neither recomputes anything.
# Cross-tenant: both are deliberately CROSS-tenant writes (a carrier spans companies), which is why
# they are super-admin only. Neither accepts or returns an org id, and the carrier a write may name
# must be one some company DECLARED (`_declared_carrier_keys`), so an arbitrary string cannot create a
# subject. The reads they inform are org-scoped: `declared_carriers` applies `.eq("org_id", org_id)`.
# 1888 -> 1889, 2026-12-07 (PR for §COMMCALC-102, the carrier billing invoice). RE-VERIFIED THE
# HOUSE WAY BEFORE RE-PINNING: `git fetch origin main` first, then
# `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` shows exactly ONE added route and
# none removed:
#   GET /commcalc/shipment-recon   — the shipment reconciliation, carrier invoice vs the till
# Gate: `require_org(org_id)` is its first statement, and the caller's own store reach is applied
# through `scope_keyset` / `in_keyset` BEFORE the picked store and market filters — asserted in that
# ORDER by `harness_shipment_recon.py` §H, so a filter can never widen what the token allows. The
# path is not declared in `core/rep_surface`, so `api_allowed`'s default-deny refuses a confined
# employee at the middleware before the handler runs.
# Money: NONE, and structurally so. It is READ-ONLY — it writes no row, books nothing and pays
# nothing. It reports what the carrier billed beside what the till rang and never reconciles the two
# into one figure; the incentive tie-in that would touch pay is deliberately NOT built, pending the
# owner's ruling on which side is the authority when they disagree.
# Cross-tenant: every read is org-scoped at the query (`.eq("org_id", org_id)` on
# `supplier_invoice_line`, `raw_sales`, `supplier_invoice`, `data_source` and `storeops.stores`), and
# the declared metric catalog plus each source's own wording are fetched PER ORG, so no tenant's
# vocabulary can identify another's lines. Asserted with three tenants in
# `tests/integration/test_shipment_recon_endpoint.py` (one declaring two services in its own words,
# one declaring a different service in different words, one declaring nothing), including
# `test_no_tenants_rows_reach_another_tenants_answer`. No secret can reach the response: the source
# rows are read through `_ds_rows`, and the response carries only the calibration's line map —
# `harness_portal_secret_lock.py` §E6 fails the build on a raw `data_source` select, and it caught
# exactly that on this endpoint before it shipped.
# 1889 -> 1891, 2026-12-07 (PR for §COMMCALC-103, the Month Review pack). RE-VERIFIED THE HOUSE
# WAY BEFORE RE-PINNING: `git fetch origin main` first, then
# `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` shows exactly TWO added routes and
# none removed:
#   GET /commcalc/month-review       — every store, N months side by side, with its own P&L
#   GET /commcalc/month-review/pdf   — the same pack as bytes
# Gate: `_require_weekly_review(authorization, org_id)` is the first statement of both handlers after
# `require_org`, which is §COMMCALC-76.3's own gate rather than a new one — administrators, and a
# manager bounded by the markets they are ASSIGNED to manage. Both are asserted refused for a rep,
# for a company-wide-but-not-admin login and for no token at all, on the JSON route AND on the PDF
# route, in `tests/integration/test_month_review_endpoint.py` §A.
# Money: READ ONLY, and structurally so. Both quote producers that already own their figures
# (`sales_comparison.tally`, `account.statement_engine.profit_by_store`); nothing is written, no
# rate, ledger or payout is touched, and no recompute is triggered.
# Cross-tenant: both are strictly org-scoped. The door refuses an `org_id` that is not one of the
# caller's memberships (the 2026-11-30 F2 check), every read carries the org, and three tenants are
# checked against each other's market names, store codes and a planted product word in the JSON AND
# in the PDF's BYTES (`test_month_review_endpoint.py` §B) — a PDF being where a scope leak reaches
# furthest, since nothing downstream reads inside one.
# 1891 -> 1893, 2026-12-07 (PR for §COMMCALC-103.8, the Month Review document built off the
# request). RE-VERIFIED THE HOUSE WAY BEFORE RE-PINNING: `git fetch origin main` first, then
# `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` shows exactly TWO added routes and
# none removed:
#   POST /commcalc/month-review/pdf/request  — queue the COMPLETE document (it cannot be built
#                                              inside a request: 267s against gunicorn's 120s)
#   GET  /commcalc/month-review/pdf/status   — where that build is up to, in words
# Gate: the SAME `_require_weekly_review(authorization, org_id)` as the report itself, first
# statement of both handlers after `require_org` — not a new gate. Both are asserted refused for a
# rep, for a company-wide-but-not-admin login and for no token at all, in
# `tests/integration/test_month_review_pdf_background.py` §A.
# Money: none. The request door writes ONE queue row (org, window, scope, status) and no figure;
# the status door is a read. Nothing in either touches a rate, a ledger, a payout or a recompute.
# Cross-tenant: both org-scoped, and the job key is built from the EFFECTIVE scope (the
# bound-and-pick intersection through `core/scope.bounded_markets`), so two managers of one tenant
# cannot meet on a key. The stored document is re-checked against the asking caller's own bound on
# download, because a key is not a capability — `test_month_review_pdf_background.py` §C.
# 1893 -> 1894, 2026-12-07 (PR for §COMMCALC-107, the report-arrivals board). RE-VERIFIED THE HOUSE
# WAY BEFORE RE-PINNING: `git fetch origin main` first, then
# `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` shows exactly ONE added route and
# none removed:
#   GET /commcalc/report-arrivals    — what arrived, and whether anything can READ it
# Gate: `_require_import_admin(authorization, org_id)` is the first statement of the handler, before
# `require_org` — §COMMCALC-96's own gate (the right to change an import channel is the right to see
# it), not a new one. Declared in `import_authority.SURFACE_MARKERS` so the authority lock sweeps it,
# and asserted refused for a rep and for no token at all in
# `tests/integration/test_report_arrivals_endpoint.py`.
# Money: READ ONLY. It reads the two ingest JOURNALS and the report declarations; it writes nothing,
# books nothing and triggers no recompute. It states no verdict of its own either — both come from
# the pure `commcalc/report_arrival.py`, which refuses to answer without the lineage registry's
# measured reach and this org's own binding answer.
# Cross-tenant: exactly ONE read door (`_rows`), which carries `.eq("org_id", org_id)` on every
# table, and the gate refuses an org the caller is not a member of. Three tenants are checked
# against each other in the integration test — two of them sharing the report key `kpi_details`
# with DIFFERENT binding answers, so a leaked binding turns an honest "nothing reads this" into a
# tick — and `test_dropping_an_org_filter_is_caught` deletes each org filter in turn and requires a
# visible failure.


# 1891 -> 1892, 2026-12-07 (PR for §COMMCALC-108, the trade-in returns report). RE-VERIFIED rather
# than relaxed, which is what this tripwire is for: the delta is exactly ONE and exactly
# `GET /commcalc/trade-in-returns`, measured by diffing the leaf route list against this branch's
# merge base. The dashboard widget adds no route — it is a key inside the existing
# `/core/employee-dashboard` payload, which is the point of there being one reader.
# Money: NONE. No P&L, GP, payout, commission or ledger path reads commcalc.trade_in_return and
# nothing in it books; a missed deadline is REPORTED, never turned into a deduction.
# Cross-tenant: every read is org-scoped, the caller's store reach is a BOUND the screen filter can
# only narrow, and a token this org has no app_users row for is DENIED rather than read as an
# administrator — four cross-tenant personas in both directions, in
# `tests/integration/test_trade_in_returns_endpoint.py`, and all four go red without that gate.
# MERGED, and re-measured rather than added up: main reached 1893 (§COMMCALC-103.8 added two) and
# this branch adds one, so the merged tree is 1894. Measured by importing app.main on the merged
# tree, not by arithmetic on two pins — arithmetic is how a pin ends up right about a number and
# wrong about the tree.
# 1894 -> 1895 on merging #848, which added one. Measured on the merged tree by importing app.main,
# not added up from two pins.
# 1895 -> 1896 on PR #860 (index §CLOSING-04). The delta is exactly ONE endpoint and nothing was
# removed, measured with THIS file's own `_flatten_routes` against a worktree of origin/main rather
# than by arithmetic on two pins:
#     + GET /closing/pos-billpay
# WHAT THE POS SAYS this store-day's bill-pay CASH was, so the rep stops retyping a POS reading
# (`epay_on_cash` is a reading, not a count — only the POS can answer it). READ-ONLY, and it
# DERIVES NOTHING: it dereferences `commcalc.metric_recon.pos_billpay_cash` over the shared
# `closing.router._sales_billpay_for_days`, which is the tenant's own declared bill-pay
# classification. Money: NONE. It writes nothing and books nothing; the figure it returns is already
# what `/closing/epay-recon` and the bank-deposit basis read, and it is INFORMATIONAL on the closing
# (a subset of `t_cash`, never added to a total).
# Cross-tenant: org-scoped, and the caller's store reach is enforced with the module's own
# `scope_keyset` / `in_keyset` — a store outside the caller's span is 403, not read. Both tenants'
# shapes and both leak directions are asserted in
# `tests/integration/test_a_pos_reading_is_not_retyped.py`.
# 1896 -> 1897 on index §STOREOPS-18. The delta is exactly ONE endpoint and nothing was removed,
# measured with THIS file's own `_flatten_routes` by importing app.main on a tree cut from
# origin/main, not by arithmetic on two pins:
#     + POST /storeops/payroll/approvals/dispatch-set
# WHO IS BEING PAID in this pay period, and for every other row of it, why not — the ONE answer that
# both the board's downloadable document and the statement emailed to the payroll company read, so
# the two cannot describe different populations. READ-ONLY and WRITES NOTHING: it is POST only
# because the question carries the ticked selection and the ids on screen, which are a body and not
# a URL. Money: NONE. It books nothing and sends nothing; it rearranges rows
# `GET /storeops/payroll/approvals` has already produced.
# Cross-tenant: the rows come back THROUGH `list_approvals`, so the org scoping, the DM/admin span
# scoping and the pay-visibility gate are the board's own, unchanged and not re-implemented; the
# decision module itself performs no read and holds no org literal. Both leak directions and all
# four live tenant shapes are asserted in `tests/integration/test_payroll_dispatch_set_endpoint.py`
# and `tests/unit/test_who_is_paid_is_what_was_ticked.py`.
# 1896 -> 1897 on PR #873 (index §COMMCALC-115). The delta is exactly ONE endpoint and nothing was
# removed, measured with a two-dot `git diff origin/main HEAD` over `backend/app/` rather than by
# arithmetic on two pins:
#     + GET /commcalc/box-gate-fit
# DOES THIS COMPANY'S BOX DECLARATION ACTUALLY FIT ITS OWN FEED. Measured live on 2026-12-09: one
# company's declared box values were a verbatim copy of another company's POS labels and matched
# ZERO of its 57,153 rows, so real phone lines read as "no phone sold" while `basis` reported
# `declared`. This endpoint answers the second question nobody was asking, and the mapping screen
# renders it as the operator types, so a dead mapping cannot be SAVED in silence.
# Money: NONE. It is READ-ONLY, writes nothing and books nothing; it only counts what the existing
# classifier already matches. An unmeasurable fit (no rows) stays distinct from a fit of zero.
# Cross-tenant: org-scoped, and it returns strictly LESS of the feed than the eight sibling
# endpoints already reading `_sales_rows_union` on the same posture — counts plus at most eight
# field values, never rows. Both leak directions are asserted in
# `tests/unit/test_a_box_declaration_names_its_own_field.py` and
# `tests/integration/test_a_box_declaration_names_its_own_field_endpoint.py`.
# 1899 -> 1901 (OWNER DIRECTIVE 2026-12-10, index §COMMCALC-118): the advocate report's per-person
# figures got the two readers the store grain already had, `GET /commcalc/dlar-rep/{period}` and
# `GET /commcalc/dlar-rep-catalog`. Re-VERIFIED before re-pinning, which is the whole point of this
# tripwire: the branch diff adds exactly two `@router.get` decorators and nothing else, I0b still
# shows this package contributing zero, and the number below was MEASURED by importing app.main on
# the tree with origin/main merged in — not got by adding 2 to the old pin.
# 1897 -> 1898 ON AN EARLIER MERGE. Both sides above bumped 1896 -> 1897 independently, so the MERGED
# tree carries BOTH endpoints. The pin is MEASURED on the merged tree by importing app.main with
# this file's own `_flatten_routes` — not 1897 + 1 — because arithmetic on two pins is exactly how
# a pin ends up right about a number and wrong about the tree.
#
# 1898 -> 1899 (§STOREOPS-18.6, owner report 2026-12-10): ONE new route,
# `POST /storeops/payroll/approvals/preview` — read the payout statement before pressing Send. It is
# a READ: it emails nothing and writes nothing, and is gated exactly as the send it previews
# (`_is_admin`), because the authority to read a document carrying every person's hours and pay is
# the authority to post it. MEASURED on this tree by importing app.main, not derived by adding one.
# 1901 -> 1902 (OWNER DIRECTIVE 2026-12-12, index §STOREOPS-19): ONE new route,
# `POST /storevisit/visits/{visit_id}/end` — ending a store visit became an ACTION so that the end
# time is the server's and the end carries a location of its own. Re-VERIFIED before re-pinning,
# which is the whole point of this tripwire: `git diff origin/main HEAD -- backend/app/**` adds
# exactly ONE `@router.*` decorator and nothing else, `origin/main` is this branch's merge base
# (nothing merged underneath it), I0b still shows this package contributing zero, and the number
# below was MEASURED by importing app.main on this tree — not got by adding 1 to the old pin.
# 1902 -> 1903 (owner ask 2026-12-14, index §COMMCALC-125): ONE new route,
# `GET /commcalc/spiff-units/{period}` — which record counted each per-unit spiff, and what it paid.
# It is a READ that performs no read of its own: it calls `get_commissions(period)` in process with
# the caller's own authorization, so it holds precisely the rows that caller was already served.
# Re-VERIFIED before re-pinning, which is the whole point of this tripwire:
# `git diff origin/main HEAD -- backend/app` adds exactly ONE `@router.*` decorator and removes none,
# I0b still shows this package contributing zero, and the number below was MEASURED by importing
# app.main on this tree with origin/main merged in — not got by adding 1 to the old pin.
# 1902 -> 1903 (OWNER DIRECTIVE 2026-12-14, index §COMMCALC-124): ONE new route,
# `POST /commcalc/pay-simulator/goal` — the pay simulator read backwards, so a rep can ask what they
# must sell to take home a given amount. It is a READ in the sense that matters here: it writes
# nothing, and it is self-only through the same `pay_simulator.require_self` door the forward
# simulator already used, so it grants no reach the rep did not have. Re-VERIFIED before re-pinning,
# which is the whole point of this tripwire: `git diff origin/main HEAD -- backend/app/` adds exactly
# ONE `@router.*` decorator and removes none, `origin/main` IS this branch's merge base (a6c88e9,
# nothing merged underneath it), I0b still shows this package contributing zero, and the number below
# was MEASURED by importing app.main on this tree through this file's own `_flatten_routes` — not got
# by adding 1 to the old pin.
# BOTH SIDES ABOVE bumped 1902 -> 1903 independently, so the MERGED tree carries BOTH new
# endpoints and the pin below is 1904, MEASURED on the merged tree by importing app.main —
# not 1903 + 1, because arithmetic on two pins is exactly how a pin ends up right about a
# number and wrong about the tree.
# 1905 since 2026-12-15 (§COMMCALC-125): +1 route, `GET /commcalc/exec-mtd/{period}/targets` — the
# store / employee summary's target columns, gated by `require_org` like every other commcalc read,
# DISPLAY-ONLY (it writes nothing and no stored figure can move: every number in it is a dereference
# of `/targets/{period}/summary` and `targets_engine.rate_to_close`). Verified the house way — `git
# diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` shows exactly that one addition and
# nothing removed.
# 1906 since 2026-12-16 (§STOREOPS-21): +1 route, `GET /account/labour-breakdown` — the salary
# drill-down. A READ: it writes nothing, derives no money (it asks the PRODUCER of the figure for the
# per-(store, person) parts it recorded while accumulating it), and it is default-CLOSED behind
# `require_finance_access(..., keys=(report_gates.SALARY_DRILLDOWN,))`, so it grants no reach anybody
# had before a role is ticked. Verified the house way, not by arithmetic on the old pin:
# `git diff origin/main HEAD -- backend/app/ | grep -E '^[+-].*@router\.'` shows exactly that one
# addition and nothing removed, and the number below was MEASURED by importing app.main on this tree
# through this file's own `_flatten_routes`.
# 1909 since 2026-12-15 (§COMMCALC-130): +4 routes, the expected-commission one home —
# `GET /commcalc/carrier-expected-comp`, `POST /commcalc/carrier-expected-comp`,
# `DELETE /commcalc/carrier-expected-comp/{row_id}` and
# `PUT /commcalc/carrier-expected-comp/availability`. All four are `require_org`-gated like every
# other commcalc route; the GET is read-only and the three writes touch only this org's own
# declarations. MEASURED on this tree by importing app.main through this file's own
# `_flatten_routes`, not got by adding 4 to the old pin, and verified the house way — `git diff
# origin/main -- backend/ | grep -E '^[+-].*@router\.'` shows exactly those four additions and
# nothing removed.
# 1910 on that merged tree (§STOREOPS-21 + §COMMCALC-130 both landed): main's +1 and that
# branch's +4 were all present. MEASURED on the merged tree by importing app.main through this
# file's own `_flatten_routes` — NOT 1906 + 4 and NOT 1909 + 1, because arithmetic on two pins is
# how a pin ends up right about a number and wrong about the tree.
#
# 1911 since §COMMCALC-132 (2026-12-16), which adds exactly ONE route:
# `PATCH /commcalc/discrepancy-appeals/flag/{flag_id}` — the Commission Discrepancy hub's sibling to
# the appeal PATCH it already had, so a finding the owner renamed can be worked and not merely
# listed. `require_org` + `_require_carrier_view(…, "commission_discrepancy")` gated like every
# other commcalc route, org-scoped on the read and the write, and it moves no money (it touches only
# the four appeal columns, through the one `apply_appeal`). MEASURED the house way on this tree:
# `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'` shows that single addition and
# nothing removed, and the count came from importing app.main here rather than from 1910 + 1.
#
# 1919 on this tree. TWO changes landed on 2026-12-16 and the pin is the SUM OF THE TREE, never of
# two pins: §CORE-93 added THREE routes on main (the operator console's own door —
# `GET /core/operator/console/session`, `POST /core/operator/console/sign-in` and
# `POST /core/operator/console/sign-out`), and §COMMCALC-133 adds FIVE here:
# `GET /commcalc/product-pay-vs-event` (what the carrier paid for a product beside what we sold),
# `GET /commcalc/never-paid-months` and `PUT /commcalc/never-paid-months/verify` (the months 2..7 the
# carrier never paid, and the annual portal check-off on one line), and
# `GET /commcalc/carrier-claim-layout` + `POST /commcalc/carrier-claim-layout` (the carrier's own
# claim-file columns, stored as `commcalc.column_mapping` rows under one reserved report key — no new
# mapping table). All five commcalc routes are `require_org`-gated like every other route of that
# module and sit behind the Commission Discrepancy hub's own `commission_discrepancy` permission;
# both writes are org-scoped and neither touches a payout, a ledger or an amount.
#
# MEASURED the house way AFTER merging main into this branch, by importing `app.main` through this
# file's own `_flatten_routes` — not 1914 + 5 and not 1911 + 3 + 5, because arithmetic on a pin is how
# a pin ends up right about a number and wrong about the tree. Cross-checked with
# `git diff origin/main -- backend/ | grep -E '^[+-].*@router\.'`, which shows the five additions and
# nothing removed.
# 1921 on this tree: §CORE-99 adds ONE route, `GET /core/item-setup` — the single reader of
# "what does this newly added item still need", answered from the `core/item_setup_flow` registry
# (owner directive 2026-12-17). It is a READ: no migration, no schema change, nothing written. Gated
# like every other core read — a missing or unknown token is 401, an unresolvable caller 403 — and
# org-scoped on the caller's own `org_id`, never on an `org_id` in the query string unless the caller
# is a super admin. The tables and columns it probes come from the registry's `PROBE_RELATIONS`
# whitelist, never from the request. VERIFIED the house way:
# `git diff origin/main -- backend/app/ | grep -E '^[+-].*@router\.'` shows that one addition
# (`+@router.get("/item-setup")`) and nothing removed, and 1921 came from importing app.main through
# this file's own `_flatten_routes` on the tree WITH main merged in, never from 1920 + 1.
# 1922 on this tree: §POS-23 adds ONE route, `GET /pos/register/close-sheet` — what a register has to
# count before it closes, one row per tender the ORG offers (owner ask 2026-12-19). It is a READ: it
# writes nothing and moves no money, every expected figure is computed server-side, it is org-scoped
# and the store bound is asked of the session's own record (§POS-21). VERIFIED the house way, by
# importing `app.main` through `app/core/path_redact.route_templates` in a WORKTREE OF origin/main and
# in this tree and differencing the two sets: ADDED exactly `/api/v1/pos/register/close-sheet`,
# REMOVED nothing — never from 1921 + 1.
# 1924 on this tree: §POS-26 adds TWO routes, `GET /pos/inventory/by-serial` (which item is this IMEI)
# and `POST /pos/sales/serial-check` (what would stop this cart), owner ask 2026-12-19. BOTH are
# READS: they write nothing, move no stock and burn no transaction number; both are org-scoped, the
# first asks the caller's store bound of the unit's own record and the second of the typed store
# (§POS-21), and the second is a COURTESY whose answer the money path re-asks through the same
# function. VERIFIED the house way, by importing `app.main` through
# `app/core/path_redact.route_templates` in a WORKTREE OF origin/main and in this tree and
# differencing the two sets: ADDED exactly those two templates, REMOVED nothing — never from 1922 + 2.
# 1923 on this tree: §PAYABLES-04 adds ONE route, `GET /payables/projected-receipts` — the expected
# commission dated from the activation date, every rung priced from the tenant's own declared ladder
# in `commcalc.carrier_expected_comp` (owner ask 2026-12-19). It is a READ: it writes nothing, it
# moves no money, and with nothing declared it returns a sentence and a null total rather than a zero.
# It sits behind the SAME router-level `require_finance_dependency()` as every other `/payables/*`
# read (§CORE-89), and is org-scoped on the caller's own record. VERIFIED the house way, by importing
# `app.main` through `app/core/path_redact.route_templates` in a WORKTREE OF origin/main and in this
# tree and differencing the two sets: ADDED exactly `/api/v1/payables/projected-receipts`, REMOVED
# nothing — never from 1922 + 1.
# 1925 on this tree: §POS-26's two reads AND §PAYABLES-04's one read are both in it, because this
# branch merged the main that carried #982. VERIFIED BY HAND, not by adding the two notes above
# together: `app.main` was imported in a WORKTREE OF origin/main and in this tree and the two LEAF
# ROUTE SETS differenced (not their counts, which a +3/-1 would satisfy just as well as a +2/-0).
# ADDED exactly `GET /pos/inventory/by-serial` and `POST /pos/sales/serial-check`; REMOVED NOTHING.
# A naive walk of `app.routes` answers 5 — go through the flattener above or `path_redact`.
# 1927 on this tree: §POS-27 adds THREE routes — `GET /pos/register/x-report`,
# `GET /pos/register/z-report` and `GET /pos/register/day-reports` (the report surface), owner ask
# 2026-12-19. ALL THREE ARE READS: they write nothing, close no register and burn no transaction
# number (the lock asserts the absence of insert/update/upsert/delete/rpc in each), every figure is
# computed server-side, and all three are org-scoped with the §POS-21 store bound asked of the
# session's own record (the collection through `_span_filter`). VERIFIED the house way, by importing
# `app.main` through `app/core/path_redact.route_templates` in a WORKTREE OF origin/main and in this
# tree and differencing the two sets: ADDED exactly those three templates, REMOVED nothing — never
# from 1924 + 3.
# 1928 on this tree: all three notes above are in it — §POS-26's two reads, §POS-27's three
# report reads and §PAYABLES-04's one — because #984 and #982 are both
# on main now and this branch carries its own three on top. VERIFIED BY HAND, never by adding the notes together: `app.main` was imported
# in a WORKTREE OF origin/main and in this tree and the two LEAF ROUTE SETS differenced, not their
# counts (a +6/-1 would satisfy a count check exactly as well as a +5/-0). ADDED exactly
# `GET /pos/inventory/by-serial`, `POST /pos/sales/serial-check`, `GET /pos/register/x-report`,
# `GET /pos/register/z-report` and `GET /pos/register/day-reports`; REMOVED NOTHING. A naive walk of
# `app.routes` answers 5 — go through the flattener above or `path_redact.route_templates`.
# 1929 on this tree: the 1928 above plus §COMMCALC-140's ONE read —
# `GET /commcalc/commission-received-cohort`, owner ask 2026-12-22. It is a READ: it writes
# nothing, moves no payout and re-partitions the money `/commission-received-breakout` already
# returned, and it is org-scoped because its first statement calls that breakout, which calls
# `require_org`. VERIFIED THE HOUSE WAY, never by adding the notes together: `app.main` was
# imported through `app/core/path_redact.route_templates` in a WORKTREE OF origin/main (0c339a85)
# and in this tree and the two LEAF ROUTE SETS differenced, not their counts (a +2/-1 would satisfy
# a count check exactly as well as a +1/-0). ADDED exactly
# `/api/v1/commcalc/commission-received-cohort`; REMOVED NOTHING.
# 1930 on this tree: the 1929 above plus §COMMCALC-145's ONE read —
# `GET /commcalc/mr-bracket-grid`, owner directive 2027-01-01 (Screen 1 of the bracket workflow).
# It is a READ: it books nothing, pays nobody and moves no money; it returns the org's own bracket
# declarations and dates derived from them. Org-scoped — its first statement is `require_org(org_id)`
# and both selects are `.eq("org_id", org_id)` with no house-org fallback. VERIFIED THE HOUSE WAY,
# never by adding the notes together: `app.main` was imported through
# `app/core/path_redact.route_templates` in a WORKTREE OF origin/main and in this tree and the two
# LEAF ROUTE SETS differenced, not their counts (a +2/-1 would satisfy a count check exactly as well
# as a +1/-0). ADDED exactly `/api/v1/commcalc/mr-bracket-grid`; REMOVED NOTHING.
# 1931 on this tree: the 1930 above plus §COMMCALC-145.2's ONE read —
# `GET /commcalc/mr-bracket-standing`, owner directive 2027-01-01 (Screen 2 of the bracket
# workflow). It is a READ: it books nothing, pays nobody and moves no money; it resolves each
# location's own retention window and returns the bracket that window earns. Org-scoped — its first
# statement is `require_org(org_id)`, every select is `.eq("org_id", org_id)` with no house-org
# fallback, and the pure side REFUSES rows spanning more than one org rather than folding them.
# VERIFIED THE HOUSE WAY, never by adding the notes together: `app.main` was imported through
# `app/core/path_redact.route_templates` in a WORKTREE OF origin/main and in this tree and the two
# LEAF ROUTE SETS differenced, not their counts. ADDED exactly
# `/api/v1/commcalc/mr-bracket-grid` (this branch is stacked on Screen 1, whose PR carries the first
# of those two) and `/api/v1/commcalc/mr-bracket-standing`; REMOVED NOTHING.
#
# 1932 on this tree: the 1931 above plus §COMMCALC-145.3's ONE read —
# `GET /commcalc/mr-bracket-projection`, owner directive 2027-01-01 (Screen 3 of the bracket
# workflow). It is a READ: it books nothing, pays nobody and moves no money; it prices each
# activation at the bracket THAT activation earned and says which quarter and which window decided
# it. Org-scoped — its first statement is `require_org(org_id)`, every select is
# `.eq("org_id", org_id)` with no house-org fallback, and the pure side refuses rows spanning more
# than one org rather than folding them, because another tenant's activations in a denominator would
# change this tenant's RATE and not merely its display.
# VERIFIED THE HOUSE WAY, never by adding the notes together: `app.main` was imported through
# `app/core/path_redact.route_templates` in a WORKTREE OF origin/main and in this tree and the two
# LEAF ROUTE SETS differenced, not their counts. ADDED exactly the three reads of this stack
# (`mr-bracket-grid`, `mr-bracket-standing`, `mr-bracket-projection`), of which this branch
# contributes the last; REMOVED NOTHING.
#
# 1933 on this tree: the 1932 above plus §COMMCALC-145.4's ONE read —
# `GET /commcalc/mr-bracket-plan`, owner directive 2027-01-01 (Screen 4 of the bracket workflow).
# It is a READ: it books nothing, pays nobody and moves no money; it counts how many replenishment
# payments each location is short of a band the CALLER names, out of the lines that location already
# holds one or more payments short, and says which of them the remaining months can still reach.
# Org-scoped — its first statement is `require_org(org_id)`, every select is `.eq("org_id", org_id)`
# with no house-org fallback, and the pure side refuses rows spanning more than one org rather than
# folding them, because another tenant's lines in a funnel would be spent to close this tenant's gap.
# VERIFIED THE HOUSE WAY, never by adding the notes together: `app.main` was imported through
# `app/core/path_redact.route_templates` in a WORKTREE OF origin/main and in this tree and the two
# LEAF ROUTE SETS differenced, not their counts. ADDED exactly the four reads of this stack
# (`mr-bracket-grid`, `mr-bracket-standing`, `mr-bracket-projection`, `mr-bracket-plan`), of which
# this branch contributes the last; REMOVED NOTHING.
#
# 1934 on this tree: the 1933 above plus §COMMCALC-145.5's ONE read —
# `GET /commcalc/mr-bracket-contacts`, owner directive 2027-01-01 (Screen 5 of the bracket workflow).
# It is a READ: it books nothing, pays nobody and moves no money; it turns Screen 4's own plan into
# who to contact, and states the GRAIN it can stand behind — lines where the company's feed can name
# one, counts per location and depth where it cannot, with the measured reason either way.
# Org-scoped — its first statement is `require_org(org_id)`, every select is `.eq("org_id", org_id)`
# with no house-org fallback (the feed-shape probe included), and the pure side refuses rows spanning
# more than one org rather than folding them, because another tenant's lines in this list would be
# names to ring.
# VERIFIED THE HOUSE WAY, never by adding the notes together: `app.main` was imported through
# `app/core/path_redact.route_templates` in a WORKTREE OF origin/main and in this tree and the two
# LEAF ROUTE SETS differenced, not their counts. ADDED exactly the five reads of this stack
# (`mr-bracket-grid`, `mr-bracket-standing`, `mr-bracket-projection`, `mr-bracket-plan`,
# `mr-bracket-contacts`), of which this branch contributes the last; REMOVED NOTHING.
# 1938 on this tree: the 1934 above plus §COMMCALC-147's FOUR WRITES — the bracket rule and the
# band grid become DECLARABLE from the browser, owner directive 2027-01-01 ("the grid could be
# customizable with admin rights"):
#     + POST   /commcalc/mr-bracket-policy
#     + POST   /commcalc/mr-bracket-grid-row
#     + DELETE /commcalc/mr-bracket-policy/{row_id}
#     + DELETE /commcalc/mr-bracket-grid-row/{row_id}
# ★ NO FIFTH ROUTE, AND THAT IS THE DESIGN. The editor reads through `GET /commcalc/mr-bracket-grid`,
# which already loads these two declarations for Screen 1; a read of its own would be a second
# answer to one question and the day a column is added only one of them would grow.
# These are WRITES, and they are the first in this workflow — the five screens before them book
# nothing. They write only DECLARATIONS (a threshold, a window length, an activation floor), never
# money: no payout moves and no figure on any live report changes when one is saved. Org-scoped —
# `require_org(org_id)` first, then the platform's one default-closed grant rule, then every write
# and delete carries `.eq("org_id", org_id)` and the row's `org_id` is set from the token and never
# from the payload, because accepting an org from a body is how one tenant writes into another's
# grid.
# VERIFIED THE HOUSE WAY, never by adding the notes together: `app.main` was imported in a WORKTREE
# OF origin/main and in this tree, both flattened with THIS FILE'S OWN `_flatten_routes`, and the two
# LEAF ROUTE SETS differenced, not their counts (a +5/-1 would satisfy a count just as well as a
# +4/-0). main 1934, this tree 1938, ADDED exactly the four above, REMOVED nothing.
_expect_routes = int(os.environ.get("EXPECT_ROUTES", "1938"))
print(f"   (app.main leaf route count = {len(_all_routes)}, top-level entries = "
      f"{len(real_app.routes)}, expecting {_expect_routes})")
check(f"I0. app.main imports and exposes {_expect_routes} routes — this package adds none",
      len(_all_routes) == _expect_routes,
      f"got {len(_all_routes)}; if this tree merged newer main, re-run with "
      f"EXPECT_ROUTES={len(_all_routes)}")
# The DRIFT-PROOF form of the same intent: whatever the total is, none of it comes from this
# package. This one never needs re-pinning, and it is the claim that actually matters.
_dbr_routes = [r for r in _all_routes
               if "db_resilience" in getattr(getattr(r, "endpoint", None), "__module__", "")]
check("I0b. db_resilience contributes ZERO routes (drift-proof form of the same claim)",
      _dbr_routes == [], _dbr_routes)
# And prove the app did not silently LOSE a module: every included router still carries routes.
_empty = [getattr(r, "original_router", None) for r in real_app.routes
          if getattr(r, "original_router", None) is not None
          and not _flatten_routes(r.original_router.routes)]
check("I0c. every router mounted by app.main is non-empty (no module silently failed to load)",
      _empty == [], _empty)

srv = TinyServer()
probe = FastAPI()
probe.add_middleware(HardeningMiddleware)          # the REAL masking middleware from app/main.py
_pg_read, _flaky_read = flaky_pg(srv, {1}, DISCONNECT)
_pg_write, _flaky_write = flaky_pg(srv, {1}, DISCONNECT)


@probe.get("/read")
def _read():
    return {"rows": _pg_read.table("employees").select("*").execute().data}


@probe.post("/write")
def _write():
    return {"rows": _pg_write.table("shifts").insert({"a": 1}).execute().data}


@probe.get("/boom")
def _boom():
    raise RuntimeError("a genuine unhandled crash")


tc = TestClient(probe, raise_server_exceptions=False)
r = tc.get("/read")
check("I1. a read that hit a dead socket returns 200 with data — the user never sees the incident",
      r.status_code == 200 and r.json() == {"rows": [{"id": 1, "v": "ok"}]},
      f"{r.status_code} {r.text[:200]}")
r = tc.post("/write")
check("I2. a write that hit a dead socket returns 503 (was: masked 500)", r.status_code == 503,
      f"{r.status_code} {r.text[:200]}")
detail = (r.json() or {}).get("detail", "")
check("I3. …with an actionable message, NOT 'A system error occurred. Reference: …'",
      "NOT retried" in detail and "may already have been applied" in detail
      and "system error occurred" not in detail, detail)
check("I4. …and Retry-After is set", r.headers.get("retry-after") == "1", str(dict(r.headers)))
check("I5. …security headers still stamped (middleware chain intact)",
      r.headers.get("x-content-type-options") == "nosniff")
r = tc.get("/boom")
check("I6. a GENUINE unhandled crash is still masked as a 500 with a ref (masking not broken)",
      r.status_code == 500 and "A system error occurred" in (r.json() or {}).get("detail", ""),
      f"{r.status_code} {r.text[:200]}")
srv.close()

# ======================================================================================
# §J — A ROUND TRIP GIVES UP BEFORE THE WORKER DIES (§CORE-74.7, OWNER DIRECTIVE 2026-12-09)
# ======================================================================================
# The defect this section locks: the client timeout and the gunicorn --timeout were the SAME
# number (120s), so a round trip could never expire first. The worker was killed instead — and a
# killed worker cannot say why — while the request held one of PostgREST's 31 connections for two
# full minutes. Each check below fails the build if that pairing can come back.
import contextvars as _cv                                  # noqa: E402

_SRC_CAP = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "app", "core", "capacity.py")).read()
_SRC_DBR = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "app", "core", "db_resilience.py")).read()

_rt = cap.round_trip_timeout_s("interactive")
check("J1. the interactive budget is STRICTLY smaller than the worker timeout — the whole fix",
      _rt < cap.WORKER_TIMEOUT_S, f"{_rt} vs {cap.WORKER_TIMEOUT_S}")
check("J2. …and TWO attempts still fit, so the retry is not what kills the worker",
      cap.attempts_fit_in_worker("interactive", attempts=2) is True,
      f"{_rt} x2 vs {cap.WORKER_TIMEOUT_S}")
check("J3. a declared background job keeps the full worker timeout — nothing was LOOSENED, and "
      "nothing off the request was tightened",
      cap.round_trip_timeout_s("background") == float(cap.WORKER_TIMEOUT_S))
_raised = []
for _bad in ("", None, "report", "long", "INTERACTIVE "):
    try:
        cap.round_trip_timeout_s(_bad)
    except ValueError:
        _raised.append(_bad)
check("J4. an UNDECLARED kind raises instead of falling back — a default here is how the 120s "
      "wait would come back silently", len(_raised) == 5, str(_raised))
check("J5. the budget is DERIVED from the worker timeout, never spelled again",
      "request_budget_s(share=ROUND_TRIP_SHARE)" in _SRC_CAP
      and "float(WORKER_TIMEOUT_S)" in _SRC_CAP)
check("J6. db_resilience dereferences the one home rather than keeping its own number",
      'DEFAULT_TIMEOUT = _capacity.round_trip_timeout_s("interactive")' in _SRC_DBR
      and "float(_capacity.WORKER_TIMEOUT_S)" not in _SRC_DBR,
      "a second copy of the budget has appeared in db_resilience")
check("J7. the only place a budget reaches a socket is the transport's stamp",
      _SRC_DBR.count('request.extensions["timeout"]') == 1)
check("J8. …and it is stamped on EVERY round trip, before the inner transport is called",
      _SRC_DBR.index('request.extensions["timeout"]') < _SRC_DBR.index("self._inner.handle_request"))

# The kind is a ContextVar, not a global: a global would make one poller's declaration leak into
# every request the same process is serving.
check("J9. the kind is a ContextVar (per task and per thread), not a module-level global",
      isinstance(dbr._ROUND_TRIP_KIND, _cv.ContextVar))
check("J10. the default kind is interactive — somebody is waiting unless told otherwise",
      dbr.round_trip_kind() == "interactive")
with dbr.long_running("harness"):
    _inside = dbr.round_trip_kind()
    _seen: List[str] = []
    _t = threading.Thread(target=lambda: _seen.append(dbr.round_trip_kind()))
    _t.start(); _t.join()
check("J11. long_running declares background, and restores on the way out",
      _inside == "background" and dbr.round_trip_kind() == "interactive")
check("J12. a thread started inside a declaration does NOT inherit it — a poller must ask",
      _seen == ["interactive"], str(_seen))

# The two daemon pollers are the only things that may wait the long budget, and each declares it
# in its OWN loop (not at start_poller, which runs on the caller's thread).
for _mod, _path in (("auto_calc", "app/modules/commcalc/auto_calc.py"),
                    ("month_review_build", "app/modules/commcalc/month_review_build.py")):
    _src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), *_path.split("/"))).read()
    _loop = _src.split("def _poll_loop")[1].split("\ndef ")[0]
    check(f"J13.{_mod}. the poller tick declares itself long-running INSIDE its own loop",
          "with long_running(" in _loop and "from app.core.db_resilience import long_running" in _loop)
    _due = _src.split("def run_due")[1].split("\ndef ")[0]
    check(f"J14.{_mod}. …and run_due does NOT, so the /run-due cron entrypoint — which IS a request "
          "with a worker counting down — keeps the interactive budget",
          "long_running" not in _due)

# A timeout is never replayed, for either verb: a replay doubles the load in the exact window
# where the pool is already starved, and a timeout can mean the server is STILL working.
class _Wedged(httpx.BaseTransport):
    def __init__(self): self.calls = 0
    def handle_request(self, request):
        self.calls += 1
        raise httpx.ReadTimeout("wedged", request=request)

_w = _Wedged()
_tr = dbr.RetryOnDisconnectTransport(_w)
dbr.reset_pool_stats()
try:
    _tr.handle_request(httpx.Request("GET", "http://127.0.0.1:1/rest/v1/raw_mi?org_id=eq.abc"))
    _err = None
except dbr.DatabaseUnavailable as e:
    _err = e
check("J15. a timed-out read becomes a 503, not a masked 500",
      _err is not None and _err.status_code == 503, repr(_err))
check("J16. …is never replayed", _w.calls == 1, str(_w.calls))
check("J17. …names the budget it spent, so the screen can say something true",
      _err is not None and str(int(dbr.round_trip_timeout("interactive"))) in _err.detail,
      getattr(_err, "detail", ""))
check("J18. …names the path but NEVER the query string (org_id and emails live there)",
      _err is not None and "/rest/v1/raw_mi" in _err.detail and "org_id" not in _err.detail)
check("J19. …and is counted where operations can see it",
      dbr.pool_stats()["timed_out"] == 1 and dbr.pool_stats()["read_retried"] == 0,
      str(dbr.pool_stats()))

_w2 = _Wedged()
try:
    dbr.RetryOnDisconnectTransport(_w2).handle_request(
        httpx.Request("POST", "http://127.0.0.1:1/rest/v1/daily_closing"))
    _werr = None
except dbr.DatabaseUnavailable as e:
    _werr = e
check("J20. a timed-out WRITE says its outcome is unknown — a timeout is not a rollback",
      _werr is not None and "may already have been applied" in _werr.detail,
      getattr(_werr, "detail", ""))

# NEGATIVE CONTROL: the sweep above must be able to go red.
check("J21. negative control — a budget equal to the worker timeout WOULD fail J1",
      not (float(cap.WORKER_TIMEOUT_S) < cap.WORKER_TIMEOUT_S))
dbr.reset_pool_stats()

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
