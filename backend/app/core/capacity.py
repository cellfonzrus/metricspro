"""THE ONE HOME for "how many requests may this platform serve at once" (§CORE-74).

OWNER, 2026-12-08, with every screen sitting on its loading state: *"Does it slow down when people
do the closing"* — then, told that the ceiling was about a hundred concurrent users: *"If that is
the case then we need to fix the lag right now we have only 50 stores, what will happend if one
company with 100 stores comes on board"*, and *"150 is just a number it should be optimized to 1000
stores atleast"*.

It does slow down at closing time, and the reason had already been MEASURED. The 1,000-user load
test of 2026-10-28 (`/mnt/project-files/load-test-2026-10-28/`, the real app against a 15 ms
stand-in Supabase) established all of the following, and none of it is an estimate:

    requests in flight = (gunicorn workers) x (threads per worker)

Every endpoint here is a blocking function by deliberate policy (`harness_nav_perf` — an `async def`
doing blocking I/O stalls the whole event loop, which cost this platform a SEV-1 on 2026-07-30), so
FastAPI runs each one on a thread from the per-worker pool and holds that thread for the request's
ENTIRE chain of Supabase round trips. At the Dockerfile's `-w 2` that is **80 requests in flight for
the whole product, every tenant together**. Request 81 waits.

| concurrent users | req/s | slowest page | timed out |
|---|---|---|---|
| 100 | 62.1 | 5.1 s | 0 |
| 200 | 53.8 (DOWN) | 27.1 s | 0 |
| 1,000 @ 2 workers | 26.5 | 46.8 s | **228** |
| 1,000 @ 4 workers | 45.5 | 46.8 s | **0** |

Throughput FALLING from 100 to 200 users is congestion collapse: past the ceiling every request is
queueing rather than being served. It is not CPU (45% idle at 1,000 users) and it was not the
connection pool (100, above the 80 slots — the thread ceiling bound first).

WHY THIS FILE EXISTS AT ALL, which is the house rule and not a new idea. That test's
recommendation #1 was "raise the worker count" — 1.6x the throughput and every timeout gone, for no
code change. **Six weeks later nothing had been raised**, because the number lived as the literal
`2` inside a shell expansion in `backend/Dockerfile`, where no code could read it, no test could
assert on it and no build could fail over it. A fact the platform's behaviour turns on, with no
home, is a fact nobody owns. So: ONE home, dereferenced by the Dockerfile that launches the server,
by the thread pool the requests land in, by the connection pool that carries them, and by the
request budgets that have to be slices of the same timeout.

AND THE NUMBERS ARE COUPLED IN TWO DIRECTIONS, which is the part nothing had written down — and
which I got wrong on the first attempt, caught by this module's own test:

  * INSIDE a worker. Each gunicorn worker is its own process with its OWN httpx connection pool, so
    the pool it needs is one connection per THREAD (40), not one per request the platform can have
    in flight. A pool narrower than the thread count moves the queue from the thread pool to the
    connection pool and the extra threads buy nothing. `SUPABASE_MAX_CONNECTIONS` defaults to 100,
    comfortably above 40, which is why the load test found the pool was never the binding
    constraint — and why the worker count is NOT bounded by it. My first version divided the pool by
    the thread count and capped every machine at two workers, which is the opposite of the fix.
  * OUTSIDE, at the database. `workers x threads` is also how many requests can be hitting
    PostgREST — and therefore Postgres — AT ONCE. That ceiling belongs to the database instance, not
    to this application, so it is declared as something an operator MEASURES and passes in; this
    module will not invent a number for somebody else's server. Raising workers raises pressure on
    the database, and on 2026-12-08 that database stopped answering altogether. That outage is not
    root-caused (see the index section), so this is stated as the real coupling it is rather than
    as a diagnosis: more workers is more concurrent load on the one component that fell over.

WHAT THIS FILE IS NOT. It is not a scheduler, a limiter or a throttle, and it performs no I/O, reads
no clock and imports nothing from this application. It is arithmetic over declared numbers, so that
a capacity question can be ANSWERED rather than estimated, and so that the day somebody changes one
of them a test says what else has to move. The *other* half of serving 1,000 stores is the middle
term of the equation — the round trips each page costs (88 on the worst page measured) — and that is
per-endpoint work this module only gives the yardstick for.

PURE. Standard library only.
"""

#: Threads per worker: anyio's default thread-pool size, which is what Starlette hands a blocking
#: endpoint. Declared rather than imported so this module stays dependency-free and so the number
#: the equation uses is the number the server is told to run (`configure_thread_pool` sets it).
THREADS_PER_WORKER = 40

#: Workers when nothing better can be measured. Two is what the platform ran for its whole life and
#: what the load test showed to be a third of the throughput it could have had; it survives ONLY as
#: the floor for a machine whose size we cannot read, never as the answer for a machine we can.
DEFAULT_WORKERS = 2

#: THE CEILING ON WHAT THIS MODULE WILL CHOOSE BY ITSELF, and the reason it exists.
#:
#: `2 x CPUs + 1` on the 4-CPU container this was written on computes NINE workers — 360 requests
#: able to hit the database at once, from 80. But only FOUR was ever measured (the 2026-10-28 load
#: test: 4 workers, 1,000 users, every one of 228 timeouts gone). Nine is extrapolation, and it
#: would be extrapolation applied on the evening the database stopped answering altogether for
#: reasons that are NOT root-caused — so raising concurrent database load ninefold, unasked, on the
#: one component that fell over, is exactly the change not to make automatically.
#:
#: So the computed default stops at what has been MEASURED, and anything beyond it is an operator's
#: deliberate `WEB_CONCURRENCY`, made with a memory graph in front of them. This is a ceiling on
#: *inference*, not on capacity: the override is never second-guessed.
MEASURED_SAFE_WORKERS = 4

#: What one gunicorn worker of this application really costs, watched during the 1,000-user runs
#: (317 MB rising to 349 MB). Used to bound the computed default: a worker count the container
#: cannot afford is an out-of-memory kill, which is a worse outage than a queue.
WORKER_RSS_MB = 320

#: Headroom left to the container for everything that is not a worker — the interpreter's shared
#: pages, the background flushers and pollers, and a burst's worth of response buffers.
RESERVED_MB = 256

#: httpx's `max_connections` for the injected Supabase pool (`core/db_resilience.pool_limits`, whose
#: `SUPABASE_MAX_CONNECTIONS` default this is). PER WORKER PROCESS — see the second note above.
DEFAULT_MAX_CONNECTIONS = 100

#: The gunicorn `--timeout`: a request still working after this has its worker KILLED, and a killed
#: worker cannot say why, so the screen falls through to its own empty-state copy and reads as
#: MISSING DATA rather than as a failure. That is how the Month Review pack came back blank for one
#: tenant on 2026-12-07 (§COMMCALC-103.7). Every request budget in the platform is a slice of this
#: number and must be derived from it, never spelled again.
WORKER_TIMEOUT_S = 120


def _int_or_none(v):
    """An env/caller value as a positive int, or None. Never raises — this module is on the path
    that starts the server, and a parse error here would be a container that does not boot."""
    try:
        n = int(str(v).strip())
    except (TypeError, ValueError, AttributeError):
        return None
    return n if n > 0 else None


def in_flight(*, workers, threads=THREADS_PER_WORKER):
    """THE EQUATION: how many requests this platform can have in flight at once. PURE."""
    w = _int_or_none(workers) or DEFAULT_WORKERS
    t = _int_or_none(threads) or THREADS_PER_WORKER
    return w * t


def max_rps(*, in_flight, round_trips, latency_s):
    """Requests/second this many slots can serve, given a page's round trips and their latency.

    The load test's governing equation, written down so a capacity question has an answer:

        max req/s = slots / (round trips x latency)

    A page costing 88 round trips at 50 ms holds a slot for 4.4 seconds; 80 slots then serve ~18 of
    those a second, for the entire product. Halving the round trips does exactly what doubling the
    workers does and costs no memory, which is why the per-endpoint fan-out is the term with the
    headroom.

    Degenerate shapes do not raise: a page that makes no database call, or a stand-in database that
    answers instantly, is bounded by the slot count itself. A capacity helper that can raise is a
    capacity helper nobody calls from a diagnostic.
    """
    slots = _int_or_none(in_flight) or in_flight(workers=DEFAULT_WORKERS)
    try:
        hold_s = float(round_trips) * float(latency_s)
    except (TypeError, ValueError):
        hold_s = 0.0
    if hold_s <= 0:
        return float(slots)
    return float(slots) / hold_s


def connections_needed(*, threads=THREADS_PER_WORKER):
    """The per-worker connection pool a thread count needs, i.e. the floor for
    `SUPABASE_MAX_CONNECTIONS`. One connection per thread, because one thread holds one request's
    round trip. NOT multiplied by the worker count: each worker is a process with its own pool."""
    return _int_or_none(threads) or THREADS_PER_WORKER


def pool_is_sufficient(*, threads=THREADS_PER_WORKER, connections=DEFAULT_MAX_CONNECTIONS):
    """INVARIANT ONE, inside a worker: at least one HTTP connection per thread.

    False means the extra threads buy nothing — the queue has moved from the thread pool to the
    connection pool. Reported, never corrected silently: quietly capping the threads would hide a
    deliberate operator decision, and quietly widening the pool would hide its cost.
    """
    conns = _int_or_none(connections) or DEFAULT_MAX_CONNECTIONS
    return connections_needed(threads=threads) <= conns


def db_load_is_within(*, workers, threads=THREADS_PER_WORKER, db_ceiling=None):
    """INVARIANT TWO, at the database: can the instance serve `workers x threads` at once?

    `db_ceiling` is a property of the Postgres/PostgREST instance, so it has NO default here and an
    unknown ceiling returns None — *unknown*, never *fine*. An absent measurement that reads as a
    pass is how a platform grows past a limit nobody checked.
    """
    ceiling = _int_or_none(db_ceiling)
    if ceiling is None:
        return None
    return in_flight(workers=workers, threads=threads) <= ceiling


def describe(*, workers, threads=THREADS_PER_WORKER, connections=DEFAULT_MAX_CONNECTIONS,
             db_ceiling=None):
    """The whole capacity shape, with a REMEDY THAT NAMES THE SETTING when an invariant fails.

    A warning that does not say which knob to turn sends a reader looking, so each remedy names the
    variable and the number to put in it.
    """
    w = _int_or_none(workers) or DEFAULT_WORKERS
    t = _int_or_none(threads) or THREADS_PER_WORKER
    conns = _int_or_none(connections) or DEFAULT_MAX_CONNECTIONS
    slots = in_flight(workers=w, threads=t)
    pool_ok = pool_is_sufficient(threads=t, connections=conns)
    db_ok = db_load_is_within(workers=w, threads=t, db_ceiling=db_ceiling)
    # A remedy names the SETTING to change and no vendor: §19.36 fails the build on the word
    # "Supabase" in a backend string the setup boundary would not recognise as a hint.
    remedies = []
    if not pool_ok:
        remedies.append(
            "each worker may run %d requests at once but its database pool carries %d — raise "
            "SUPABASE_MAX_CONNECTIONS to %d, or the extra threads only move the queue"
            % (t, conns, connections_needed(threads=t)))
    if db_ok is False:
        remedies.append(
            "%d requests may hit the database at once but the instance was measured at %d — "
            "lower WEB_CONCURRENCY, cut the round trips per page, or raise the instance"
            % (slots, _int_or_none(db_ceiling)))
    return {
        "workers": w,
        "threads_per_worker": t,
        "in_flight": slots,
        "connections_per_worker": conns,
        "db_concurrency": slots,
        "db_ceiling": _int_or_none(db_ceiling),
        "worker_timeout_s": WORKER_TIMEOUT_S,
        "round_trip_timeout_s": round_trip_timeout_s("interactive"),
        "sufficient": pool_ok,
        "db_within_ceiling": db_ok,
        "remedy": " · ".join(remedies),
    }


def default_workers(*, cpus, mem_mb):
    """How many workers this machine should run, from what the machine actually is.

    `2 x CPUs + 1` is the conventional starting point for a request-bound service, bounded twice:

    bounded by MEMORY (a worker is ~320 MB and an OOM kill is worse than a queue) and by
    `MEASURED_SAFE_WORKERS`, because a default nobody measured is a guess this module should not be
    making on its own behalf — see that constant for why four and not nine. It is
    deliberately NOT bounded by the connection pool: that pool is per worker process, so adding a
    worker adds its own pool and the two do not trade off. Dividing the pool by the thread count
    here was my first version's bug and it capped every machine at two workers.

    Floor of 1: a machine too small or too opaque to measure still has to SERVE. `cpus`/`mem_mb`
    both unreadable falls back to the declared `DEFAULT_WORKERS` rather than to the floor, because
    "we could not measure" is not "this machine is tiny".
    """
    c, m = _int_or_none(cpus), _int_or_none(mem_mb)
    if c is None and m is None:
        return DEFAULT_WORKERS
    want = (2 * c + 1) if c else DEFAULT_WORKERS
    want = min(want, MEASURED_SAFE_WORKERS)
    if m is not None:
        want = min(want, max(1, (m - RESERVED_MB) // WORKER_RSS_MB))
    return max(1, want)


def request_budget_s(*, share):
    """A request budget as a SLICE of the worker timeout. PURE.

    Every expensive read in the platform needs one (§COMMCALC-103.7), and every one of them must be
    derived from `WORKER_TIMEOUT_S` rather than spelling 90 again — raise the timeout without the
    budget and the budget is measuring nothing; raise the budget to the whole timeout and the kill
    simply moves to the response, after the work has been paid for.

    A share of 1.0 or more is REFUSED rather than clamped, because clamping would let a caller ask
    for the whole timeout and believe it got it.
    """
    s = float(share)
    if not (0 < s < 1):
        raise ValueError(
            "a request budget is a slice of the %ds worker timeout, so its share must be between "
            "0 and 1 (got %r) — a budget equal to the timeout just moves the kill to the response"
            % (WORKER_TIMEOUT_S, share))
    return round(WORKER_TIMEOUT_S * s, 3)


#: WHICH KINDS OF WORK may ask for a round-trip budget. There is no third kind and no default: a
#: caller that has not said which it is doing must not be able to get an answer (§CORE-49.10's rule,
#: at the transport).
ROUND_TRIP_KINDS = ("interactive", "background")

#: THE SLICE OF THE WORKER TIMEOUT one INTERACTIVE database round trip may wait.
#:
#: 0.2 of 120s = 24s, chosen so that the worst case — a GET that times out and is replayed once by
#: `db_resilience.RetryOnDisconnectTransport` — is 48s and still leaves the request half its life to
#: answer. The slowest round trip ever MEASURED on this platform is 17.4s (`raw_mi` before the
#: §CORE-74 indexes; 5.8ms after), so 24s is above every real query and far below the 120s that let
#: a wedged database hold a connection until the worker was killed.
ROUND_TRIP_SHARE = 0.2


def round_trip_timeout_s(kind):
    """How long ONE database round trip of this KIND may wait. PURE.

    `interactive` is a slice of `WORKER_TIMEOUT_S`, so it can never equal it: a wait as long as the
    waiter's own life is not a timeout, it is just a slower way to be killed. `background` is the
    full worker timeout — a declared job off the request keeps exactly today's behaviour, which is
    why this change can only ever TIGHTEN a path and never loosen one.

    An undeclared kind RAISES. A default here would be the defect it exists to prevent: every
    caller that forgot to say what it was doing would silently get the long wait back.
    """
    k = str(kind).strip() if kind is not None else ""
    if k not in ROUND_TRIP_KINDS:
        raise ValueError(
            "a database round trip must declare its kind, one of %s (got %r) — there is no "
            "default, because a default here is how the 120s wait came back"
            % (", ".join(ROUND_TRIP_KINDS), kind))
    if k == "background":
        return float(WORKER_TIMEOUT_S)
    return request_budget_s(share=ROUND_TRIP_SHARE)


def attempts_fit_in_worker(kind, *, attempts):
    """Do `attempts` round trips of this kind fit inside the worker's life? PURE.

    The retry wrapper may replay a GET once, so the honest worst case is TWO waits. If two did not
    fit, the retry would be what killed the worker — the bug in another dress.
    """
    n = _int_or_none(attempts)
    if n is None:
        raise ValueError("attempts must be a positive int (got %r)" % (attempts,))
    return round_trip_timeout_s(kind) * n < WORKER_TIMEOUT_S


def gunicorn_flags(*, workers):
    """The `-w` and `--timeout` flags for the server, so `backend/Dockerfile` spells no number.

    Printed by `python -m app.core.capacity` at container start. An unusable override degrades to
    the declared default instead of refusing to serve: a container that will not boot is a worse
    outage than a container with two workers.
    """
    w = _int_or_none(workers) or DEFAULT_WORKERS
    return "-w %d --timeout %d" % (w, WORKER_TIMEOUT_S)


def configure_thread_pool(threads=THREADS_PER_WORKER):
    """Tell anyio how many blocking endpoints this worker may run at once. Best-effort.

    Called from the application's startup hook. This is the ONLY place the thread ceiling is set, so
    the equation above describes the server that is really running and not the one anyio happens to
    default to. Never raises: a worker that fails to widen its pool must still serve on the default.
    """
    t = _int_or_none(threads) or THREADS_PER_WORKER
    try:
        import anyio.to_thread
        anyio.to_thread.current_default_thread_limiter().total_tokens = t
        return t
    except Exception:
        return None


def _machine():
    """(cpus, mem_mb) of THIS container, best-effort, honouring cgroup limits.

    `os.cpu_count()` reports the HOST's cores, which on a shared platform is not what this container
    may use, and `/proc/meminfo` reports the host's RAM for the same reason. The cgroup v2 files are
    the container's own answer, so they are preferred and the host values are the fallback.
    """
    import os
    cpus = None
    try:
        with open("/sys/fs/cgroup/cpu.max") as fh:
            quota, period = fh.read().split()
        if quota != "max":
            cpus = max(1, int(float(quota) / float(period)))
    except Exception:
        pass
    if cpus is None:
        try:
            cpus = len(os.sched_getaffinity(0))
        except Exception:
            cpus = os.cpu_count()
    mem_mb = None
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            with open(path) as fh:
                raw = fh.read().strip()
            if raw and raw != "max":
                got = int(raw) // (1024 * 1024)
                #  An unset cgroup limit is reported as a huge sentinel, not as "max".
                if 0 < got < 1024 * 1024:
                    mem_mb = got
                    break
        except Exception:
            continue
    if mem_mb is None:
        try:
            with open("/proc/meminfo") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        mem_mb = int(line.split()[1]) // 1024
                        break
        except Exception:
            pass
    return cpus, mem_mb


def resolved_workers(env=None):
    """The worker count to run: the operator's `WEB_CONCURRENCY` if usable, else this machine's.

    The operator override stays FIRST and is never second-guessed — somebody who sets it has a
    reason and usually a memory graph in front of them. Only an unusable value falls through.
    """
    import os
    env = os.environ if env is None else env
    override = _int_or_none(env.get("WEB_CONCURRENCY"))
    if override:
        return override
    cpus, mem_mb = _machine()
    return default_workers(cpus=cpus, mem_mb=mem_mb)


if __name__ == "__main__":   # pragma: no cover - the container's entrypoint asks for the flags
    import sys
    try:
        print(gunicorn_flags(workers=resolved_workers()))
    except Exception:
        # The server MUST start. Anything unexpected here falls back to the declared default
        # rather than leaving the Dockerfile's command substitution empty.
        print(gunicorn_flags(workers=DEFAULT_WORKERS))
        sys.exit(0)
