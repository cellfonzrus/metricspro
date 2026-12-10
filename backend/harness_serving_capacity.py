"""HARNESS — HOW MANY REQUESTS THIS PLATFORM MAY SERVE AT ONCE, AND WHY IT COULD NOT (§CORE-74).

OWNER, 2026-12-08, with every screen stuck on its loading state: *"Does it slow down when people do
the closing"*, then *"we need to fix the lag right now we have only 50 stores, what will happend if
one company with 100 stores comes on board"*, then *"150 is just a number it should be optimized to
1000 stores atleast"*.

THREE SEPARATE FACTS CAME OUT OF THAT EVENING, and this harness holds all three in place because
each of them had already been found once and then quietly un-wired or left undone.

  1. THE CEILING WAS INVISIBLE. `requests in flight = workers x threads`. The 2026-10-28 load test
     measured it, named it, and recommended raising the worker count — 1.6x throughput, all 228
     timeouts gone, no code change. SIX WEEKS LATER NOTHING HAD BEEN RAISED, because the number
     lived as the literal `2` in a shell expansion in `backend/Dockerfile`, where no code could read
     it, no test could assert on it, and no build could fail over it. §CORE-74 gives it one home.
  2. THE AUDIT WRITE DOUBLED THE TRAFFIC. The same test's finding 4: one insert per request, half of
     all database traffic on a cheap endpoint. Measured on production tonight: **1,541,470** single
     row inserts into `core.access_log`. §CORE-74.2 batches them.
  3. THE OUTAGE WAS NOT THE LOAD AT ALL, and this is the part a harness can protect. 5-8 people were
     online. What the database's own `pg_stat_statements` showed was 16 HOURS of query time spent on
     full-table scans, because of the ONE thing nobody had checked: `core/feed_read` pages EVERY
     feed with `ORDER BY id`, and of the tables it pages, **ZERO of 17** had an index ending in
     `id`. §CORE-74.7 (migration 1153) adds them and this harness refuses to let a new feed land
     without the same question being answered.

WHAT THIS HARNESS PROVES
  A · the capacity equation and its two invariants are arithmetic over DECLARED numbers, including
      that an unknown database ceiling reads as UNKNOWN and never as fine.
  B · the Dockerfile DEREFERENCES the home — it spells no worker count and no timeout of its own —
      and still always boots.
  C · nothing else keeps a second copy of the thread count, the worker count or the timeout. This is
      the check that would have caught `month_review`'s 90.0 drifting away from a 120 it never knew
      had moved.
  D · the audit trail is BUFFERED, BOUNDED, and loses nothing to a failed write — and the request
      path performs no insert of its own.
  E · the off-request writer drains the audit buffer on the audit trail's cadence, not billing's.
  F · EVERY feed table the shared reader pages is either indexed by migration 1153 or explicitly
      excused with a reason. A new ingest table reds this build until somebody answers the question.

  python3 backend/harness_serving_capacity.py
"""
import os
import re as _re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core import capacity                                    # noqa: E402
from app.core import access_log                                  # noqa: E402
from app.modules.billing import usage_flush                      # noqa: E402
from app.modules.commcalc import data_lineage_registry as _dlr    # noqa: E402
from app.modules.commcalc import month_review as _mr              # noqa: E402

PASS = FAIL = 0
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f"\n        {detail}" if detail else ""))


def _read(*parts):
    path = os.path.join(ROOT, *parts)
    return open(path, encoding="utf-8").read() if os.path.isfile(path) else ""


def _refuses(fn):
    """Did `fn` raise? Used where the REFUSAL is the behaviour under test."""
    try:
        fn()
        return False
    except Exception:
        return True


def _fresh():
    access_log.BUFFER.drain()
    access_log.BUFFER.reset_dropped()


def _writes_one_batch():
    """200 buffered rows must leave as ONE insert, not 200."""
    _fresh()
    writes = []
    for i in range(200):
        access_log.BUFFER.add({"seq": i})
    n = access_log.flush_now(writer=lambda rows: writes.append(list(rows)))
    _fresh()
    return n == 200 and len(writes) == 1 and len(writes[0]) == 200


def _restores_on_failure():
    _fresh()
    for i in range(10):
        access_log.BUFFER.add({"seq": i})
    failed = access_log.flush_now(writer=lambda rows: (_ for _ in ()).throw(RuntimeError("522")))
    held = access_log.BUFFER.size()
    seen = []
    again = access_log.flush_now(writer=lambda rows: seen.extend(rows))
    _fresh()
    return failed == 0 and held == 10 and again == 10 and len(seen) == 10


def _bounded():
    """Neither incoming traffic NOR a restore after a failed write may grow it without limit."""
    _fresh()
    for i in range(access_log.BUFFER_MAX_ROWS + 500):
        access_log.BUFFER.add({"seq": i})
    by_traffic = access_log.BUFFER.size()
    access_log.flush_now(writer=lambda rows: (_ for _ in ()).throw(RuntimeError("down")))
    for i in range(200):
        access_log.BUFFER.add({"seq": 10 ** 6 + i})
    by_restore = access_log.BUFFER.size()
    _fresh()
    return by_traffic == access_log.BUFFER_MAX_ROWS and by_restore <= access_log.BUFFER_MAX_ROWS


def _drop_is_reported():
    _fresh()
    for i in range(access_log.BUFFER_MAX_ROWS + 7):
        access_log.BUFFER.add({"seq": i})
    told = []
    access_log.flush_now(writer=lambda rows: None, on_dropped=told.append)
    after = access_log.BUFFER.dropped()
    _fresh()
    return told == [7] and after == 0


# ── A · the equation and its invariants ──────────────────────────────────────────────────────────
print("\nA · the equation, over declared numbers")

check("A1 in flight is workers x threads, and the load test's own two shapes come back out",
      capacity.in_flight(workers=2, threads=capacity.THREADS_PER_WORKER) == 80
      and capacity.in_flight(workers=4, threads=capacity.THREADS_PER_WORKER) == 160,
      "the 80 slots that produced 228 timeouts at 1,000 users, and the 160 that removed them")

check("A2 the governing equation answers a capacity question instead of estimating it",
      70 < capacity.max_rps(in_flight=80, round_trips=21, latency_s=0.05) < 80)

check("A3 and it never raises on a degenerate shape — a helper that can throw is one nobody calls "
      "from a diagnostic",
      capacity.max_rps(in_flight=80, round_trips=0, latency_s=0.05) > 0
      and capacity.max_rps(in_flight=80, round_trips=21, latency_s=0) > 0)

check("A4 INVARIANT ONE is per WORKER (the httpx pool is per process, which is the model error the "
      "unit test caught): one connection per thread, and the worker count does NOT trade against it",
      capacity.connections_needed(threads=40) == 40
      and capacity.pool_is_sufficient(threads=40, connections=100) is True
      and capacity.pool_is_sufficient(threads=160, connections=100) is False)

check("A5 INVARIANT TWO lives at the database and has NO default — an unknown ceiling reads as "
      "unknown, because an absent measurement that passes is how a platform grows past a limit "
      "nobody checked",
      capacity.db_load_is_within(workers=64, threads=40, db_ceiling=None) is None
      and capacity.db_load_is_within(workers=4, threads=40, db_ceiling=100) is False)

check("A6 a failing invariant NAMES THE SETTING and the number to put in it",
      "SUPABASE_MAX_CONNECTIONS" in capacity.describe(workers=4, threads=160)["remedy"]
      and "WEB_CONCURRENCY" in capacity.describe(workers=8, threads=40, db_ceiling=100)["remedy"])

check("A7 the two verdicts are separate fields — one answering for the other is how half a problem "
      "ships",
      capacity.describe(workers=8, threads=40, connections=100, db_ceiling=100)["sufficient"] is True
      and capacity.describe(workers=8, threads=40, connections=100,
                            db_ceiling=100)["db_within_ceiling"] is False)

check("A8 INFERENCE STOPS AT WHAT WAS MEASURED: a big container is not silently handed 2xCPU+1. "
      "Four workers is the shape the load test ran; nine is arithmetic, and nine would have been "
      "applied automatically on the evening the database fell over",
      all(capacity.default_workers(cpus=c, mem_mb=65536) == capacity.MEASURED_SAFE_WORKERS
          for c in (4, 8, 16, 64)))

check("A9 ...while an operator's own WEB_CONCURRENCY is never overruled",
      capacity.resolved_workers({"WEB_CONCURRENCY": "12"}) == 12)

check("A10 memory bounds it before anything else, because an OOM kill is worse than a queue",
      capacity.default_workers(cpus=16, mem_mb=512) == 1
      and capacity.default_workers(cpus=None, mem_mb=None) == capacity.DEFAULT_WORKERS)

check("A11 a request budget is a SLICE of the worker timeout, and a share of 1.0 is REFUSED rather "
      "than clamped — clamping would let a caller ask for the whole timeout and believe it got it",
      capacity.request_budget_s(share=0.75) == 90.0
      and _refuses(lambda: capacity.request_budget_s(share=1.0)))


# ── B · the Dockerfile dereferences it ───────────────────────────────────────────────────────────
print("\nB · the server is launched from the one home")

_DOCKER = _read("backend", "Dockerfile")
_cmd = [ln for ln in _DOCKER.splitlines() if ln.startswith("CMD ")]
_cmdline = _cmd[0] if _cmd else ""

check("B1 the Dockerfile has a CMD at all", bool(_cmdline))

check("B2 it ASKS the capacity module for its flags",
      "app.core.capacity" in _cmdline, _cmdline[:160])

#  Everything before the `||` is what the server really runs; what follows it is the boot fallback,
#  which B4 checks separately and which MUST carry a literal because it exists for the case where
#  the module could not be asked.
_served = _cmdline.split("||", 1)[0]
check("B3 and spells NO worker count or timeout of its own — the literal that sat here for six "
      "weeks is what made the load test's first recommendation unactionable",
      not _re.search(r"-w\s+\d", _served) and not _re.search(r"--timeout\s+\d", _served),
      _served[:200])

check("B4 it still ALWAYS boots: a fallback behind the substitution, so a server that cannot "
      "compute its capacity serves on the declared default rather than not starting",
      "||" in _cmdline and "-w" in _cmdline.split("||", 1)[1])

_flags = capacity.gunicorn_flags(workers=capacity.resolved_workers())
check("B5 the flags it produces are well formed and non-empty",
      bool(_re.fullmatch(r"-w \d+ --timeout \d+", _flags.strip())), _flags)

check("B6 the worker's thread pool is set FROM the home at startup, so the equation describes the "
      "server that is really running and not anyio's happenstance default",
      "configure_thread_pool" in _read("backend", "app", "main.py"))

check("B7 ...and the deploy SAYS what capacity it is running, so a slow evening is diagnosed from "
      "the logs instead of guessed at",
      "[capacity]" in _read("backend", "app", "main.py"))


# ── C · nobody keeps a second copy ───────────────────────────────────────────────────────────────
print("\nC · one home, dereferenced — never copied")

check("C1 the month-review budget IS the declared slice, not a second 90.0 that drifts",
      _mr.PL_BUDGET_S == capacity.request_budget_s(share=0.75)
      and "_capacity.request_budget_s" in _read("backend", "app", "modules", "commcalc",
                                                "month_review.py"))

_DBR = _read("backend", "app", "core", "db_resilience.py")
# RE-POINTED 2026-12-09 (§CORE-74.7), not relaxed. The client timeout WAS `_capacity.WORKER_TIMEOUT_S`
# — the same number as the gunicorn `--timeout`, so a round trip could never give up before the
# worker was killed. It now dereferences `round_trip_timeout_s`, which is itself a derived SLICE of
# that same one home. A fact that moved is re-pointed, never deleted (§CORE-10).
check("C2 the connection pool and the client timeout dereference the home too, so the pool can "
      "never be narrower than the threads it has to carry and a round trip can never outlive "
      "the worker waiting on it",
      "_capacity.THREADS_PER_WORKER" in _DBR
      and '_capacity.round_trip_timeout_s("interactive")' in _DBR
      and capacity.round_trip_timeout_s("interactive") < capacity.WORKER_TIMEOUT_S)

#  A literal search over the WHOLE backend would drown in coincidences (`120` is a page size, a
#  pixel, a minute). This looks only where a SECOND DECLARATION would live: a module-level
#  assignment of one of these numbers to a name that reads like capacity.
_SUSPECT = _re.compile(
    r"^(?P<name>[A-Z_]*(WORKER|THREAD|CONCURRENC|TIMEOUT)[A-Z_]*)\s*=\s*(?P<val>\d+)\s*(#.*)?$",
    _re.M)
_copies = []
for dirpath, _dirs, files in os.walk(os.path.join(ROOT, "backend", "app")):
    for fn in files:
        if not fn.endswith(".py"):
            continue
        full = os.path.join(dirpath, fn)
        if os.path.relpath(full, ROOT) == os.path.join("backend", "app", "core", "capacity.py"):
            continue
        for m in _SUSPECT.finditer(open(full, encoding="utf-8").read()):
            if int(m.group("val")) in (capacity.THREADS_PER_WORKER, capacity.WORKER_TIMEOUT_S,
                                       capacity.DEFAULT_WORKERS, capacity.MEASURED_SAFE_WORKERS):
                _copies.append(f"{os.path.relpath(full, ROOT)}: {m.group('name')} = {m.group('val')}")

check("C3 NO MODULE OUTSIDE capacity.py DECLARES ONE OF THESE NUMBERS AGAIN. A second copy is a "
      "future divergence, and this platform has shipped that defect three times (§19.18)",
      not _copies, "; ".join(_copies[:6]))


# ── D · the audit trail ──────────────────────────────────────────────────────────────────────────
print("\nD · the audit write, batched and bounded")

_AL = _read("backend", "app", "core", "access_log.py")

check("D1 the request path BUFFERS and does not insert",
      "BUFFER.add(row)" in _AL and ".table(\"access_log\").insert(row)" not in _AL)

check("D2 one flush carries the whole batch — the point of the change (1,541,470 single-row "
      "inserts measured on production)",
      _writes_one_batch())

check("D3 a failed write loses NOTHING: the rows go back and the next tick retries them",
      _restores_on_failure())

check("D4 ...and never raises into the caller — an audit write must not break a request",
      access_log.flush_now(writer=lambda rows: 1 / 0) == 0)

check("D5 the buffer is BOUNDED. On 2026-12-08 the database was unreachable for 21 minutes; an "
      "unbounded buffer grows for every request in such a window",
      access_log.BUFFER_MAX_ROWS > 0 and _bounded())

check("D6 what it drops is COUNTED and SAID OUT LOUD — a gap nobody can see is a gap nobody "
      "investigates",
      _drop_is_reported())

check("D7 it flushes EARLY on size, below the ceiling, so the bound is a safety net and not the "
      "buffering policy",
      access_log.FLUSH_MAX_ROWS < access_log.BUFFER_MAX_ROWS)

check("D8 the trail's exposure window is its OWN, and tighter than billing's: losing a half-minute "
      "of usage counters under-bills, which is the right direction to be wrong; losing a half "
      "minute of a forensic trail is not",
      access_log.FLUSH_SECONDS < usage_flush.FLUSH_SECONDS and access_log.FLUSH_SECONDS <= 5.0)


# ── E · one off-request writer drains it ─────────────────────────────────────────────────────────
print("\nE · the off-request writer")

_UF = _read("backend", "app", "modules", "billing", "usage_flush.py")

check("E1 the audit buffer is drained by the EXISTING off-request writer, not by a second loop — "
      "two background loops is two answers to when buffered work gets written",
      "flush_access_log_now" in _UF and "_access_log_pending" in _UF)

check("E2 the loop wakes on the SHORTEST interval any buffer asks for, so a third buffer with a "
      "tighter deadline cannot be silently slowed down by the counters' half-minute",
      usage_flush.tick_seconds() <= access_log.FLUSH_SECONDS)

check("E3 ...and each buffer is still written on its own interval rather than every tick",
      "since_usage >= FLUSH_SECONDS" in _UF)

check("E4 a graceful shutdown flushes the audit trail as well as the counters",
      "flush_access_log_now" in _UF.split("async def stop")[-1])

check("E5 the interval is read from the audit module, so there is no second copy of the cadence",
      "access_log.FLUSH_SECONDS" in _UF)


# ── F · the index the shared reader needs ────────────────────────────────────────────────────────
print("\nF · every paged feed has the index its reader asks for (§CORE-74.7)")

_FR = _read("backend", "app", "modules", "core", "feed_read.py")
_MIG = _read("database", "migrations", "1153_feed_read_index_coverage.sql")

check("F1 the shared reader still pages on `id` — the premise the whole index set rests on. If "
      "this changes, the indexes below are the wrong ones and this build must say so",
      'ORDER_KEY = "id"' in _FR and '.order(key).range(' in _FR)

#: THE INDEX SET MIGRATION 1153 CREATES, DECLARED — not a count.
#: A lower bound on a derived set goes blind the moment a member leaves: `>= 15` is satisfied by any
#: fifteen, so dropping the IMEI index and adding a different one would pass. Declared this way, an
#: index that disappears NAMES ITSELF (the subject-set lock, §CORE-42's family, caught exactly this
#: in my own first version of this check).
EXPECTED_INDEXES = {
    # the two measured full-table scans
    "ix_raw_payment_detail_org_imei",         # 1,465 ms x 15,986 calls — the outage's worst query
    "ix_vip_invoice_devices_org_serial",      # indexed on imei, looked up by serial
    # month-scoped ordered pages, proven in pg_stat_statements
    "ix_raw_mi_org_period_page",              # 30,776 s — the heaviest query in the platform
    "ix_raw_payment_detail_org_period_page",
    # whole-feed ordered pages
    "ix_raw_mi_org_id_page",
    "ix_raw_payment_detail_org_id_page",
    "ix_asset_ledger_org_id_page",
    "ix_prospect_feed_row_org_id_page",
    "ix_daily_sales_feed_org_id_page",
    "ix_raw_sales_org_id_page",
    "ix_flags_org_id_page",
    "ix_raw_comp_report_org_id_page",
    "ix_vip_invoice_devices_org_id_page",
    "ix_commission_ledger_org_id_page",
    "ix_raw_sales_invoice_org_id_page",
}

#  Statements only — a comment mentioning `create index` is prose, not a locking DDL.
_stmts = [ln.strip() for ln in _MIG.splitlines()
          if ln.strip().lower().startswith("create index")]
_declared = set(_re.findall(r"create index concurrently if not exists (\w+)", _MIG))

check("F2 migration 1153 creates EXACTLY the declared index set — an index that goes missing names "
      "itself instead of being absorbed by a count",
      _declared == EXPECTED_INDEXES,
      f"missing: {sorted(EXPECTED_INDEXES - _declared)}  unexpected: {sorted(_declared - EXPECTED_INDEXES)}")

check("F2b and EVERY index statement is CONCURRENTLY — a plain CREATE INDEX takes a write lock on "
      "the table, which at 7pm means the closing screen stops accepting",
      bool(_stmts)
      and all(st.lower().startswith("create index concurrently if not exists") for st in _stmts),
      "; ".join(st[:60] for st in _stmts
                if not st.lower().startswith("create index concurrently if not exists")))

check("F3 it carries a REVERT note naming every index it creates",
      all(f"drop index concurrently if exists commcalc.{n}" in _MIG
          for n in _re.findall(r"create index concurrently if not exists (\w+)", _MIG)),
      "a revert that misses an index cannot be followed")

#  The two measured scans, by name, so a later edit cannot drop the ones that caused the outage.
for _name, _why in (("ix_raw_payment_detail_org_imei", "the 1,465 ms scan of 297,086 rows"),
                    ("ix_vip_invoice_devices_org_serial", "indexed on imei, looked up by serial"),
                    ("ix_raw_mi_org_period_page", "30,776 s, the heaviest query in the platform")):
    check(f"F4 {_name} is declared — {_why}", _name in _MIG)

#  THE RATCHET. The table list is DERIVED from the registry that already answers "which tables
#  receive a feed", so this cannot go stale behind a hand-kept copy. A new ingest table reds the
#  build until somebody has answered "does the reader page this, and does it need an index".
_INDEXED = set(_re.findall(r"on commcalc\.(\w+) \(", _MIG))

#: Ingest tables deliberately NOT given a paging index, each with the reason. Small enough that
#: Postgres reads the whole table faster than it descends an index, or not paged by `feed_read` at
#: all. The threshold is ~10,000 rows; migration 1153 lists the measured counts.
_EXCUSED = {
    "account_statements": "2,199 rows — a scan is cheaper than an index descent",
    "store_expenses": "4,268 rows / 1.3 MB",
    "raw_dlar_rep": "646 rows / 352 kB",
    "raw_dlar_store": "248 rows / 224 kB",
    "payment_categories": "154 rows / 128 kB",
    "carrier_category_map": "19 rows / 64 kB",
    "closing_tender_def": "per-org declaration, tens of rows",
    "closing_tender_map": "per-org declaration, tens of rows",
    "raw_categories": "per-org declaration",
    "raw_catalog": "per-org declaration",
    "vendor_catalog_price": "per-org declaration",
    "store_mapping": "one row per store — 50 today, 1,000 at the owner's target, still trivial",
    "inventory_value": "snapshot, read whole",
    "ma_overview_upload": "one row per upload",
    "merchant_settlement_batch": "one row per batch",
    "merchant_settlement_day": "one row per store-day",
    "pos_tender_summary": "one row per store-day",
    "portal_metric_day": "day-keyed, read by business_date not by a page loop",
    "royalty_report": "one row per report",
    "royalty_report_line": "read per report, not paged whole",
    "trade_in_return": "new in §COMMCALC-108, thousands of rows at most",
    "activation_rebate_ledger": "read per period",
    "raw_custom_import": "per-tenant ad hoc",
    "raw_vendor_rebate": "read per period",
    "raw_ma_fulfillment": "read per period",
    "raw_epay_daily_tx": "day-keyed",
    "raw_ma_daily_tx": "day-keyed",
    "raw_ma_commission": "read per period",
    "raw_sales_product": "read per period",
    "raw_sales_invoice_tender": "read per invoice",
    "pos_builtin_sales": "built-in POS, read per day",
    "pos_builtin_daily_sales": "built-in POS, read per day",
    "daily_closing": "read per store-day",
}
_unanswered = []
for _t in sorted(_dlr.all_ingest_tables()):
    if "." in _t:          # another schema — this migration is commcalc's
        continue
    if _t in _INDEXED or _t in _EXCUSED:
        continue
    _unanswered.append(_t)

check("F5 EVERY commcalc ingest table in the registry is either indexed by 1153 or excused with a "
      "reason. A new feed cannot land without that question being answered — which is the only "
      "part of tonight that would otherwise happen again",
      not _unanswered,
      "not indexed and not excused: " + ", ".join(_unanswered))

check("F6 ...and nothing is excused that 1153 also indexes — an entry in both lists means the "
      "reason is stale and nobody would notice",
      not (_INDEXED & set(_EXCUSED)), ", ".join(sorted(_INDEXED & set(_EXCUSED))))

check("F7 the excuse list is REASONED, not a set of bare names",
      all(len(v.strip()) > 8 for v in _EXCUSED.values()))


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
