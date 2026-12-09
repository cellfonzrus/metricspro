"""Unit: "how many requests may this platform serve at once" is ONE declared fact (§CORE-74).

Written 2026-12-08, the evening the owner reported every screen sitting on its loading state and
asked *"Does it slow down when people do the closing"* and then *"it should be optimized to 1000
stores atleast"*.

It does slow down, and the reason was never a mystery: the 1,000-user load test of 2026-10-28
(`/mnt/project-files/load-test-2026-10-28/`) measured the ceiling and named the equation —

    requests in flight = (gunicorn workers) x (threads per worker)

— and found that at the Dockerfile's `-w 2` the whole platform, every tenant together, serves
**80 requests at once**, that throughput FALLS past ~150 concurrent users (62 req/s at 100 users
down to 54 at 200), and that at 1,000 users 228 requests timed out. Its recommendation #1 was to
raise the worker count, which costs no code at all. Six weeks later nothing had been raised,
because the number lived as the literal `2` inside a shell expansion in `backend/Dockerfile` and
no code could read it, reason about it, or fail a build over it.

THE CLASS, which is the house rule and not a new idea: a fact every caller needs lives in ONE home
and callers DEREFERENCE it. "How many requests may be in flight" is such a fact — the worker
count, the per-worker thread pool and the HTTP connection pool are three halves of one answer, and
when they are three literals in three files they drift, which is exactly how a platform ends up
with more threads than connections and a queue that has simply moved.

PURE: no DB, no network, no FastAPI, no environment of the host.
"""
import pytest

from app.core import capacity


class TestTheEquationIsDeclaredNotRediscovered:
    def test_in_flight_is_workers_times_threads(self):
        assert capacity.in_flight(workers=2, threads=40) == 80
        assert capacity.in_flight(workers=4, threads=40) == 160

    def test_the_measured_ceiling_is_reproduced_from_the_declaration(self):
        """The load test's own two data points, recomputed from the declaration rather than quoted.

        2 workers x 40 threads = the 80 slots that produced 228 timeouts at 1,000 users; 4 workers
        removed every one of them. A change that makes this assertion false has changed the
        platform's capacity and must say so.
        """
        assert capacity.in_flight(workers=2, threads=capacity.THREADS_PER_WORKER) == 80
        assert capacity.in_flight(workers=4, threads=capacity.THREADS_PER_WORKER) == 160

    def test_max_rps_is_the_governing_equation(self):
        """in_flight / (round trips x latency) — the load test's own formula.

        A closing screen costs 21 round trips; at 50 ms each that is 1.05 s of pure waiting, so 80
        slots serve about 76 of them a second. Stated so a capacity question can be ANSWERED
        instead of estimated in a reply.
        """
        got = capacity.max_rps(in_flight=80, round_trips=21, latency_s=0.05)
        assert 70 < got < 80

    def test_round_trips_is_the_term_with_the_headroom(self):
        """Halving the round trips does what doubling the workers does, and costs no memory."""
        base = capacity.max_rps(in_flight=80, round_trips=88, latency_s=0.05)
        more_workers = capacity.max_rps(in_flight=160, round_trips=88, latency_s=0.05)
        fewer_trips = capacity.max_rps(in_flight=80, round_trips=44, latency_s=0.05)
        assert more_workers == pytest.approx(fewer_trips, rel=0.01)
        assert fewer_trips > base

    def test_a_degenerate_request_shape_does_not_raise(self):
        """A caller asking about a page that makes no database call at all gets a number, not a
        ZeroDivisionError — a capacity helper that can raise is a capacity helper nobody calls."""
        assert capacity.max_rps(in_flight=80, round_trips=0, latency_s=0.05) > 0
        assert capacity.max_rps(in_flight=80, round_trips=21, latency_s=0) > 0


class TestTheTwoInvariantsAreSeparate:
    """Written one way, run, and corrected: the httpx pool is PER WORKER PROCESS.

    The first version of this test asserted the pool had to cover `workers x threads`, which made
    `default_workers` divide 100 connections by 40 threads and cap every machine at two workers —
    the exact opposite of the fix being shipped. Each gunicorn worker is a process with its own
    pool, so the inside-the-worker invariant is one connection per THREAD, and the worker count
    trades off against memory, not against the pool.

    The second invariant is real and lives at the database: `workers x threads` is how many
    requests can hit PostgREST at once, and that ceiling belongs to the instance, so this module
    will not invent it.
    """

    def test_inside_a_worker_the_pool_covers_its_threads(self):
        assert capacity.connections_needed(threads=40) == 40
        assert capacity.pool_is_sufficient(threads=40, connections=100) is True
        assert capacity.pool_is_sufficient(threads=160, connections=100) is False

    def test_the_default_shape_satisfies_it(self):
        assert capacity.pool_is_sufficient(
            threads=capacity.THREADS_PER_WORKER,
            connections=capacity.DEFAULT_MAX_CONNECTIONS,
        )

    def test_a_narrow_pool_carries_a_remedy_naming_the_setting(self):
        verdict = capacity.describe(workers=4, threads=160, connections=100)
        assert verdict["sufficient"] is False
        assert "SUPABASE_MAX_CONNECTIONS" in verdict["remedy"]
        assert "160" in verdict["remedy"]

    def test_a_sufficient_shape_carries_no_remedy(self):
        verdict = capacity.describe(workers=2, threads=40, connections=100)
        assert verdict["sufficient"] is True
        assert verdict["remedy"] == ""

    def test_an_unknown_database_ceiling_reads_as_unknown_never_as_fine(self):
        """An absent measurement that passes is how a platform grows past a limit nobody checked."""
        assert capacity.db_load_is_within(workers=64, threads=40, db_ceiling=None) is None
        assert capacity.describe(workers=64, threads=40)["db_within_ceiling"] is None

    def test_a_measured_database_ceiling_is_enforced_and_names_the_knob(self):
        assert capacity.db_load_is_within(workers=2, threads=40, db_ceiling=50) is False
        assert capacity.db_load_is_within(workers=2, threads=40, db_ceiling=80) is True
        assert capacity.db_load_is_within(workers=4, threads=40, db_ceiling=100) is False
        verdict = capacity.describe(workers=8, threads=40, db_ceiling=100)
        assert verdict["db_within_ceiling"] is False
        assert verdict["db_concurrency"] == 320
        assert "WEB_CONCURRENCY" in verdict["remedy"]

    def test_the_two_invariants_do_not_borrow_each_other_s_verdict(self):
        """A shape can be fine inside the worker and over the database's head, and the verdict must
        say both — one field answering for the other is how half a problem gets shipped."""
        verdict = capacity.describe(workers=8, threads=40, connections=100, db_ceiling=100)
        assert verdict["sufficient"] is True
        assert verdict["db_within_ceiling"] is False


class TestTheDefaultIsComputedFromTheMachineNotGuessed:
    """`-w 2` was a literal on every container the platform has ever run on, however big.

    The usual starting point is `2 x CPUs + 1`, bounded by the memory a worker really takes (the
    load test watched a worker sit at ~320 MB), because a worker count the container cannot afford
    is an out-of-memory kill, which is worse than a queue.
    """

    def test_it_follows_the_cpu_count(self):
        assert capacity.default_workers(cpus=1, mem_mb=4096) == 3
        assert capacity.default_workers(cpus=2, mem_mb=4096) == 4   # 2x2+1, capped at the measured 4
        assert capacity.default_workers(cpus=4, mem_mb=8192) == capacity.MEASURED_SAFE_WORKERS

    def test_memory_bounds_it_before_the_cpu_count_does(self):
        """A 512 MB container cannot hold 5 workers at ~320 MB each, whatever its CPU count says."""
        assert capacity.default_workers(cpus=4, mem_mb=512) == 1
        assert capacity.default_workers(cpus=4, mem_mb=1024) == 2
        assert capacity.default_workers(cpus=4, mem_mb=2048) == 4

    def test_it_is_never_zero_on_any_machine(self):
        """A floor of one, so a tiny or unmeasurable container still SERVES."""
        for cpus in (0, 1, 2, 64):
            for mem in (0, 64, 128, 512, 65536):
                assert capacity.default_workers(cpus=cpus, mem_mb=mem) >= 1

    def test_the_per_worker_pool_is_sufficient_whatever_the_default_computes(self):
        """Every worker the default hands out brings its own pool, so the inside-the-worker
        invariant must hold for all of them — and it must not CAP them (the corrected model)."""
        for cpus in (1, 2, 4, 8, 16):
            w = capacity.default_workers(cpus=cpus, mem_mb=65536)
            assert capacity.pool_is_sufficient(
                threads=capacity.THREADS_PER_WORKER,
                connections=capacity.DEFAULT_MAX_CONNECTIONS,
            ), "the per-worker pool must cover its own threads"
            assert w >= 3, f"{cpus} cpus should not be capped at the legacy default (got {w})"

    def test_an_unmeasurable_machine_falls_back_to_the_declared_default(self):
        assert capacity.default_workers(cpus=None, mem_mb=None) == capacity.DEFAULT_WORKERS

    def test_inference_stops_at_what_was_measured(self):
        """A big machine does NOT get `2 x CPUs + 1` handed to it automatically.

        Four workers is the shape the 1,000-user load test actually ran; nine is arithmetic. The
        difference matters most on the evening the database fell over for reasons nobody has yet
        root-caused, which is when this cap was written.
        """
        for cpus in (4, 8, 16, 64):
            assert capacity.default_workers(cpus=cpus, mem_mb=65536) == capacity.MEASURED_SAFE_WORKERS

    def test_an_operator_may_still_go_past_the_measured_ceiling_deliberately(self):
        """The cap is on this module's INFERENCE, not on the platform's capacity. Somebody who
        types a number has a reason, and `resolved_workers` must not quietly overrule them."""
        assert capacity.resolved_workers({"WEB_CONCURRENCY": "12"}) == 12
        assert "-w 12" in capacity.gunicorn_flags(workers=12)

    def test_an_unusable_override_falls_through_to_the_machine(self):
        for bad in ("", "0", "-3", "lots", None):
            got = capacity.resolved_workers({"WEB_CONCURRENCY": bad} if bad is not None else {})
            assert got >= 1


class TestTheWorkerTimeoutHasOneHomeToo:
    """`--timeout 120` was prose in `month_review`, a regex in two harnesses and a literal in the
    Dockerfile. The budget that keeps the Month Review pack from being killed is a SLICE of it, so
    the two numbers have to move together or the budget measures nothing."""

    def test_the_timeout_is_declared(self):
        assert capacity.WORKER_TIMEOUT_S == 120

    def test_a_request_budget_is_a_slice_of_it_never_the_whole(self):
        assert capacity.request_budget_s(share=0.75) == 90.0
        assert capacity.request_budget_s(share=0.75) < capacity.WORKER_TIMEOUT_S

    def test_a_share_of_one_or_more_is_refused_because_it_moves_the_kill_to_the_response(self):
        for share in (1.0, 1.5, 2.0):
            with pytest.raises(ValueError):
                capacity.request_budget_s(share=share)

    def test_the_month_review_budget_dereferences_this_home(self):
        """The existing budget must BE this slice, not a second copy of 90.0 that drifts."""
        from app.modules.commcalc import month_review

        assert month_review.PL_BUDGET_S == capacity.request_budget_s(share=0.75)
        assert month_review.PL_BUDGET_S < capacity.WORKER_TIMEOUT_S


class TestTheGunicornFlagsComeFromHere:
    """The Dockerfile asks this module for its flags instead of spelling numbers of its own, so
    raising capacity is a code change with a test and a review, not an edit to a shell string."""

    def test_the_flags_name_the_workers_and_the_timeout(self):
        flags = capacity.gunicorn_flags(workers=4)
        assert "-w 4" in flags
        assert f"--timeout {capacity.WORKER_TIMEOUT_S}" in flags

    def test_an_operator_override_is_honoured(self):
        assert "-w 7" in capacity.gunicorn_flags(workers=7)

    def test_an_unusable_override_falls_back_rather_than_refusing_to_serve(self):
        """A container that will not start is a worse outage than a container with two workers, so
        garbage in the environment degrades to the declared default and says so in the flags."""
        for bad in (0, -1, None, "four"):
            flags = capacity.gunicorn_flags(workers=bad)
            assert f"-w {capacity.DEFAULT_WORKERS}" in flags

    def test_the_flags_never_come_back_empty(self):
        assert capacity.gunicorn_flags(workers=None).strip()
