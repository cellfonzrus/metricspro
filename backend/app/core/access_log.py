"""System access log — one row per HTTP request (who · path · status · IP · GPS). Best-effort: it never
blocks the request from proceeding and never fails it if the log write errors.

WRITTEN IN BATCHES SINCE 2026-12-08 (§CORE-73.2). The 1,000-user load test of 2026-10-28 found that
one insert per request made the audit write HALF of all the database traffic on a cheap endpoint
(`/core/auth-config` = 1 real read + 1 audit write, ~176 extra inserts a second at 1,000 users) and
recommended batching it the way `billing/usage_flush` already batches the module-usage counter. The
request path now pays a LIST APPEND — no I/O, no await, no task to schedule — and one insert carries
the whole interval.

What the old shape got right and this keeps: the trail does not lose rows (the load test measured
11,405 rows for 11,405 requests), and a failed write costs nothing because the rows go back in the
buffer and the next tick retries them.

What the old shape could not have known to handle: on the evening of 2026-12-08 the database stopped
answering for over twenty minutes. A buffer with no ceiling grows for every request in such a
window, so this one is BOUNDED and what it has to drop is COUNTED and reported — an audit trail that
quietly loses rows is worse than one that admits a gap, because a gap nobody can see is a gap nobody
investigates. The oldest rows go first, so the trail closest to whatever is being investigated is
the part that survives.

It sits OUTSIDE the tenant middleware (registered after it, so it wraps it): the tenant middleware
resolves the actor and active org into context vars, then this reads them once the response is done.
GPS comes from client-sent headers (x-geo-lat / x-geo-lng / x-geo-acc) attached by the frontend API
client; when the browser hasn't granted location, GPS is simply null.
"""
import asyncio
import os
import threading
from collections import deque

from app.core.database import get_supabase_admin
from app.core import tenant_middleware as _tm
from app.core import client_ip as _cip
from app.core import path_redact as _pr

_SKIP_PREFIXES = ("/health", "/favicon", "/static", "/_next", "/openapi", "/docs", "/redoc")

# Strong refs to detached background writes so the event loop doesn't GC a pending task mid-flight.
_BG_WRITES = set()


def _env_int(name, default, floor=1):
    try:
        return max(floor, int(os.getenv(name) or default))
    except (TypeError, ValueError):
        return default


#: How long an audit row may sit in memory before it is written. Declared SEPARATELY from (and much
#: tighter than) `usage_flush.FLUSH_SECONDS`: billing may lose an interval of counters and under-bill,
#: which is the right direction to be wrong, but this trail is what a forensic question gets asked of
#: — so its exposure window to a hard crash is seconds, not half a minute.
FLUSH_SECONDS = float(_env_int("ACCESS_LOG_FLUSH_SECONDS", 2, floor=1))

#: Flush EARLY at this many rows rather than waiting for the tick, so a burst is written promptly
#: instead of accumulating. Below `BUFFER_MAX_ROWS`, so flushing-early always happens before
#: dropping starts: the ceiling is a safety net, not the buffering policy.
FLUSH_MAX_ROWS = _env_int("ACCESS_LOG_FLUSH_MAX_ROWS", 200, floor=10)

#: The ceiling. At ~1 KB a row this is a few megabytes per worker — the cost of surviving a database
#: outage without an out-of-memory kill, which would lose the buffered rows anyway AND the worker.
BUFFER_MAX_ROWS = _env_int("ACCESS_LOG_BUFFER_MAX_ROWS", 20_000, floor=1_000)


class AuditBuffer:
    """Audit rows waiting to be written. Thread-safe, bounded, order-preserving.

    Thread-safe because every gunicorn worker runs requests on ~40 threads and all of them append
    here. The lock is held for a `deque` operation and NOTHING ELSE — never across I/O — which is
    the same discipline `billing/module_usage.UsageAccumulator` keeps and the reason a per-request
    counter is safe to touch on the request path at all.
    """

    def __init__(self, max_rows=None):
        self._rows = deque()
        self._lock = threading.Lock()
        self._dropped = 0
        self._max = max_rows or BUFFER_MAX_ROWS

    def add(self, row):
        """Append one row. O(1), no I/O. Drops the OLDEST row when full, and counts it."""
        with self._lock:
            self._rows.append(row)
            while len(self._rows) > self._max:
                self._rows.popleft()
                self._dropped += 1

    def drain(self):
        """Take every pending row, oldest first, leaving the buffer empty."""
        with self._lock:
            rows, self._rows = list(self._rows), deque()
            return rows

    def restore(self, rows):
        """Put rows BACK at the FRONT after a failed write, so a database blip costs no audit row
        and the trail stays chronological. Still bounded — a write that keeps failing while traffic
        keeps arriving must not grow this without limit."""
        with self._lock:
            self._rows.extendleft(reversed(list(rows)))
            while len(self._rows) > self._max:
                self._rows.popleft()
                self._dropped += 1

    def size(self):
        with self._lock:
            return len(self._rows)

    def dropped(self):
        with self._lock:
            return self._dropped

    def reset_dropped(self):
        with self._lock:
            self._dropped = 0


#: The ONE buffer for this worker process.
BUFFER = AuditBuffer()


def should_flush_now():
    """Is the buffer full enough to write without waiting for the tick?"""
    return BUFFER.size() >= FLUSH_MAX_ROWS


def _write(rows):
    get_supabase_admin().schema("core").table("access_log").insert(rows).execute()


def flush_now(writer=None, on_dropped=None):
    """Write one batch. BLOCKING (PostgREST) — always call via a worker thread.

    Returns the number of rows written. NEVER raises: an audit write must never break a request,
    and a flusher that can throw is a flusher that stops flushing.

    `writer` is injected by the tests so the batching can be proved with no database at all.
    """
    rows = BUFFER.drain()
    lost = BUFFER.dropped()
    if lost:
        BUFFER.reset_dropped()
        try:
            (on_dropped or _report_dropped)(lost)
        except Exception:
            pass
    if not rows:
        return 0
    try:
        (writer or _write)(rows)
        return len(rows)
    except Exception as e:
        BUFFER.restore(rows)
        try:
            print("WARN [access-log] %d audit row(s) deferred to the next tick: %s"
                  % (len(rows), str(e)[:200]), flush=True)
        except Exception:
            pass
        return 0


def _report_dropped(n):
    """A dropped audit row is a GAP IN THE TRAIL and is said out loud, once per flush."""
    print("WARN [access-log] audit buffer full — %d row(s) DROPPED and are not in core.access_log; "
          "the database was unreachable or too slow for longer than the buffer holds" % n,
          flush=True)


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class AccessLogMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "") or ""
        method = (scope.get("method") or "GET").upper()
        if method == "OPTIONS" or any(path.startswith(p) for p in _SKIP_PREFIXES):
            return await self.app(scope, receive, send)

        headers = {k.decode().lower(): v.decode() for k, v in (scope.get("headers") or [])}
        _tm._set_actor(None)   # reset so a prior request's actor can never leak into an anonymous one
        status = {"code": None}

        async def _send(msg):
            if msg.get("type") == "http.response.start":
                status["code"] = msg.get("status")
            await send(msg)

        try:
            await self.app(scope, receive, _send)
        finally:
            try:
                actor = _tm._get_actor() or {}
                row = {
                    "org_id": _tm._ACTING_ORG.get(),
                    "actor_auth_id": actor.get("uid"),
                    "actor_email": actor.get("email"),
                    "actor_role": actor.get("role"),
                    "anonymous": not bool(actor.get("uid")),
                    "method": method,
                    # CREDENTIALS NEVER REACH THIS ROW (owner question 2026-09-20). Two public flows
                    # authenticate with a capability URL — the referral QR and the HR onboarding
                    # portal — so their PATH is the secret, and on the onboarding document routes the
                    # date-of-birth gate rides along as `?value=…`. Until this, one row held both
                    # factors in plaintext, for as long as the log is kept. `path_redact` derives what
                    # to mask from the app's OWN route templates (`{token}` names itself), so a new
                    # capability route is covered the day it is written, with no list to update here.
                    "path": _pr.redact_for_app(scope.get("app"), path)[:400],
                    "query": (_pr.redact_query_for_app(
                        scope.get("app"), path,
                        scope.get("query_string", b"").decode() or "")[:400]) or None,
                    "status": status["code"],
                    "ip": (_cip.from_scope(scope, headers) or None),   # ONE home: app/core/client_ip.py
                    "user_agent": (headers.get("user-agent") or "")[:300] or None,
                    "gps_lat": _num(headers.get("x-geo-lat")),
                    "gps_lng": _num(headers.get("x-geo-lng")),
                    "gps_accuracy_m": _num(headers.get("x-geo-acc")),
                }
                # BUFFERED, not written (§CORE-73.2). A list append: no I/O, no await, and no task
                # to schedule, so the response path pays nothing at all for the audit trail. One
                # insert then carries the whole interval instead of one insert per request, which on
                # a cheap endpoint was half of its entire database traffic. The background flusher
                # (`usage_flush._loop`, the platform's one off-request writer) drains it.
                BUFFER.add(row)
                # A burst is written promptly rather than waiting for the tick. Detached, never
                # awaited, so even this costs the response nothing; a strong ref keeps the task
                # alive until the write finishes.
                if should_flush_now():
                    task = asyncio.ensure_future(asyncio.to_thread(flush_now))
                    _BG_WRITES.add(task)
                    task.add_done_callback(_BG_WRITES.discard)
                # ── per-MODULE usage counter (owner 2026-09-05, migs 974/975) ────────────────
                # Hooked HERE because this is the one place that already has the resolved actor and
                # the validated acting org for every request, and it is already off the response
                # path. The call below is a DICT INCREMENT ONLY — no I/O, no await, nothing that can
                # stall a request; a background flusher (billing/usage_flush) writes batches every
                # 30s. Wrapped separately from the access-log write so a billing-counter bug can
                # never cost us an audit row.
                try:
                    from app.modules.billing import module_usage as _mu
                    from app.modules.billing.usage_flush import ACCUMULATOR as _ACC
                    _org = _tm._ACTING_ORG.get()
                    _c = _mu.classify(path, org_id=_org, has_actor=bool(actor.get("uid")))
                    if _org and _c["bucket"] not in ("infra",):
                        _ACC.add(_org, _c["bucket"], _mu.today_utc(),
                                 call_class=_c["call_class"], billable=_c["billable"])
                except Exception:
                    pass
            except Exception:
                pass
