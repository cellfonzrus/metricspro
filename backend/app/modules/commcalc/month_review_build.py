"""THE MONTH REVIEW PACK, BUILT OFF THE REQUEST — the queue's decisions, all pure.

Owner's choice, 2026-12-07. Shown three ways to get a COMPLETE four-month Month Review PDF for a
tenant whose books cost nearly a minute a month, he chose **"Build it in the background"**: *"You
press Download, it is prepared and then delivered. Nothing is held up."*

WHY THERE IS A QUEUE AT ALL. `account.statement_engine.profit_by_store` costs about two seconds a
store — 15.8s a month on a 25-store tenant, **55.1s a month on a 30-store one** — and
`backend/Dockerfile` runs gunicorn with `--timeout 120` and `-w 2`. §COMMCALC-103.7 bounded the
READ, so the screen now serves what one request may and fills its remaining columns in one month at
a time. A DOCUMENT cannot be filled in month by month: the PDF needs the whole pack at once, and the
only honest place to build it is off the request.

IT STORES THE PACK, NOT THE BYTES. Rendering a finished pack is milliseconds
(`notify/render.build_pack_pdf`); the four statements are the entire cost. So the stored work can
serve the PDF, a second download and anything later, and the renderer stays free to change.

THIS MODULE IS PURE AND TAKES ITS CLOCK. Everything that decides — which document is being asked
for, who may build it, what the person is told, whether a finished pack may still be used — lives
here, so the router holds no copy of it and the next report that needs a queue extends this rather
than growing its own. The I/O (the claim, the upsert, the poller thread) is at the bottom, is the
only part that touches a client, and states no rule of its own.

A NOTE ON THE PATTERN IT FOLLOWS. The house already had the queue-and-claim shape, in
`commcalc/auto_calc`: a requested-at timestamp, a claim by one conditional UPDATE so exactly one
process runs the job across gunicorn workers, a daemon poller started by `main.py` on every boot
(never `BackgroundTasks` — Starlette runs those on the request's own event loop), and the outcome
recorded where the screen reads it. That shape is copied deliberately; its TABLE is not, because its
columns are about (org, month) and these are about (org, document).

Index §COMMCALC-103.8. Migration 1152 (`commcalc.month_review_pack_run`). The code DEGRADES while
that migration waits: every read and write here is wrapped, and `unavailable()` is the sentence a
surface shows, with the live budgeted PDF still served.
"""
import hashlib
import json
import os
import threading
import time
from datetime import datetime, timezone

__all__ = [
    "TABLE", "STALE_CLAIM_S", "FRESH_FOR_S", "POLL_SECONDS", "STATUSES",
    "job_key", "claimable", "build_order", "view", "is_fresh", "unavailable",
    "available", "request_build", "read_job", "claim", "finish", "fail", "run_due", "start_poller",
]

TABLE = "month_review_pack_run"

#: HOW LONG A CLAIM MAY GO UNFINISHED before another process may take the job. A worker restarted
#: mid-build leaves `building` behind for ever, and the person who pressed Download would wait for a
#: document nobody is making. It must be LONGER than a real build — the slowest measured is 267s for
#: a four-month pack on a 30-store tenant — or a job still being built is reclaimed and paid for
#: twice, on the two workers that also serve the till.
STALE_CLAIM_S = 900

#: HOW LONG A FINISHED PACK MAY SERVE A NEW DOWNLOAD. Figures move under it — an upload lands, a
#: statement is corrected — and a document presented as today's must not be last week's. Long enough
#: that storing it is worth something, short enough that it is still today.
FRESH_FOR_S = 3600

#: The poller's tick. A queue this short does not need to be hot; a person pressing Download is told
#: it is being prepared and the screen asks again.
POLL_SECONDS = 10

STATUSES = ("queued", "building", "ready", "failed")


def unavailable():
    """The sentence a surface shows when migration 1152 has not been applied. Never a 500: the live
    budgeted PDF is still served, it is only the COMPLETE background build that is not on yet."""
    return ("the background build is not switched on for this company yet — the download will "
            "carry the months it can work out inside one request")


# ── WHICH DOCUMENT IS BEING ASKED FOR ────────────────────────────────────────────────────────────
def _label(v):
    """A scope label, folded the way the market bound folds it: case and inner whitespace, because
    `storeops.stores.market` and `commcalc.store_mapping.market` are known to differ in spelling
    (§COMMCALC-103.4) and a key that split on that would build one document twice."""
    return " ".join(str(v or "").strip().lower().split())


def job_key(*, org_id, months, markets, stores, carrier="", with_pl=True):
    """A stable, short name for ONE document: the tenant, the window, and the EFFECTIVE SCOPE.

    THE SCOPE IS PART OF THE KEY, and that is a security property rather than a nicety. A stored
    pack is a scoped document at rest — a covered manager's pack holds their markets' stores — so two
    managers of one tenant must never be able to collect each other's. The key is NOT treated as a
    capability either: the download re-resolves the caller's own bound and refuses a stored pack
    whose `effective_markets` fall outside it. But a key that ignored the scope would make that one
    check the only thing standing between them, and a key is the wrong place to be clever.

    Order-free and spelling-insensitive, so the same ask is never built (and paid for) twice.
    """
    payload = json.dumps({
        "org": _label(org_id),
        "months": sorted({_label(m) for m in (months or []) if _label(m)}),
        "markets": sorted({_label(m) for m in (markets or []) if _label(m)}),
        "stores": sorted({_label(s) for s in (stores or []) if _label(s)}),
        "carrier": _label(carrier),
        "with_pl": bool(with_pl),
    }, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


# ── WHO MAY BUILD IT ─────────────────────────────────────────────────────────────────────────────
def _now():
    return datetime.now(timezone.utc)


def _ts(v):
    """A timestamp, or None. Tolerant of the shapes PostgREST returns, because a claim decision that
    RAISES on an odd timestamp wedges the queue."""
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    s = str(v or "").strip()
    if not s:
        return None
    try:
        out = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return out if out.tzinfo else out.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _age_s(v, now):
    at = _ts(v)
    return None if at is None else max(0.0, (now - at).total_seconds())


def claimable(row, *, now=None):
    """May THIS process start building this row? Exactly one may.

    `queued` always. `building` only once the claim is STALE: a build that died must become
    claimable again, and a `building` row carrying no `claimed_at` is a bug somewhere that would
    otherwise wedge the queue for ever, so it is treated as stale rather than as running. A finished
    row — `ready` or `failed` — is never rebuilt here; a new download requests a new job.
    """
    now = now or _now()
    status = str((row or {}).get("status") or "").strip().lower()
    if status == "queued":
        return True
    if status != "building":
        return False
    age = _age_s((row or {}).get("claimed_at"), now)
    return age is None or age > STALE_CLAIM_S


def build_order(rows, *, now=None):
    """The claimable rows, OLDEST REQUEST FIRST, so a queue cannot starve its tail."""
    now = now or _now()
    keep = [r for r in (rows or []) if isinstance(r, dict) and claimable(r, now=now)]
    return sorted(keep, key=lambda r: (_ts(r.get("requested_at")) or _ts(0)
                                       or datetime.min.replace(tzinfo=timezone.utc)))


# ── WHAT THE PERSON PRESSING DOWNLOAD IS TOLD ────────────────────────────────────────────────────
def view(row, *, now=None):
    """`{state, ready, sentence, waited_s, built_at, build_seconds}` — in words, at every stage.

    `none` is NOT a failure: nobody has asked yet, and a screen must be able to tell that from a
    build that broke. A `ready` row whose `pack` is missing is reported as FAILED rather than ready,
    because that is the one state that would hand the renderer nothing and call it a document. An
    unknown status is not invented into a fifth state.
    """
    now = now or _now()
    row = row if isinstance(row, dict) else None
    status = str((row or {}).get("status") or "").strip().lower()
    waited = _age_s((row or {}).get("requested_at"), now) if row else None
    out = {"state": "none", "ready": False, "sentence": "", "waited_s": None,
           "built_at": (row or {}).get("built_at"), "build_seconds": (row or {}).get("build_seconds")}
    if waited is not None:
        out["waited_s"] = int(waited)

    if row is None or not status:
        out["sentence"] = "Nobody has asked for this document yet."
        return out
    if status == "queued":
        out["state"] = "queued"
        out["sentence"] = ("This document is being prepared. It takes a few minutes on a company "
                           "this size, and nothing else is held up while it builds.")
        return out
    if status == "building":
        out["state"] = "building"
        mins = int((waited or 0) // 60)
        out["sentence"] = ("This document is being prepared"
                           + (f" — {mins} minute{'s' if mins != 1 else ''} so far." if mins
                              else " right now.")
                           + " It will be ready to download when it finishes.")
        return out
    if status == "ready" and (row or {}).get("pack"):
        out["state"] = "ready"
        out["ready"] = True
        secs = (row or {}).get("build_seconds")
        out["sentence"] = ("This document is ready to download"
                           + (f" (it took {int(float(secs))} seconds to work out)." if secs
                              else "."))
        return out
    out["state"] = "failed"
    why = str((row or {}).get("error") or "").strip()
    if status == "ready":
        why = why or "the pack it stored is empty"
    out["sentence"] = ("This document could not be prepared"
                       + (f": {why}." if why else ".")
                       + " Pressing Download again will start a fresh attempt.")
    return out


def is_fresh(row, *, months, now=None):
    """May this FINISHED pack serve a new download, or has it gone stale?

    The window is checked as well as the age. It is already in the key, so this is the belt to that
    brace — and worth having, because serving the wrong four months is the one failure a reader
    cannot detect from the document in their hand.
    """
    now = now or _now()
    row = row if isinstance(row, dict) else None
    if not row or str(row.get("status") or "").lower() != "ready" or not row.get("pack"):
        return False
    want = sorted({_label(m) for m in (months or []) if _label(m)})
    have = sorted({_label(m) for m in (row.get("months") or []) if _label(m)})
    if want and have and want != have:
        return False
    age = _age_s(row.get("built_at"), now)
    return age is not None and age <= FRESH_FOR_S


# ── THE I/O. It states no rule: every decision above is dereferenced, never re-derived. ──────────
def _table(client):
    return client.schema("commcalc").table(TABLE)


def read_job(client, org_id, key):
    """The row, or None. A missing relation (migration 1152 unapplied) reads as None, so every
    surface degrades to the live budgeted PDF instead of 500ing."""
    try:
        res = (_table(client).select("*").eq("org_id", org_id).eq("job_key", key)
               .limit(1).execute())
        rows = list(getattr(res, "data", None) or [])
        return rows[0] if rows else None
    except Exception as e:
        print(f"WARN month-review-build read failed ({org_id} {key}): {e}")
        return None


def available(client):
    """Is the queue reachable at all — i.e. has migration 1152 been applied on this database?

    One cheap read of the queue's OWN column, and only asked when there is no row to go by: the
    surfaces have to tell "nobody has asked yet" from "the background build is not switched on
    here", and `read_job` answers None to both so that nothing 500s.
    """
    try:
        _table(client).select("job_key").limit(1).execute()
        return True
    except Exception as e:
        print(f"WARN month-review-build queue unreachable: {e}")
        return False


def request_build(client, org_id, key, *, period, months, scope, requested_by=""):
    """Queue this document, or leave a build that is already under way alone.

    IDEMPOTENT ON PURPOSE: pressing Download twice must not build a 267-second pack twice. A row
    that is `queued` or `building` is returned untouched; a `ready` row that has gone stale and a
    `failed` row are re-queued, which is what "pressing Download again starts a fresh attempt"
    means in `view`.
    """
    existing = read_job(client, org_id, key)
    if existing and str(existing.get("status") or "").lower() in ("queued", "building"):
        return existing, False
    if existing and is_fresh(existing, months=months):
        return existing, False
    row = {"org_id": org_id, "job_key": key, "period": period,
           "months": [str(m) for m in (months or [])], "scope": scope or {},
           "status": "queued", "requested_at": _now().isoformat(),
           "requested_by": requested_by or "",
           "claimed_at": None, "built_at": None, "build_seconds": None,
           "error": None, "pack": None}
    try:
        _table(client).upsert(row, on_conflict="org_id,job_key").execute()
        return row, True
    except Exception as e:
        print(f"WARN month-review-build could not queue ({org_id} {key}): {e}")
        return None, False


def claim(client, org_id, key):
    """Take this job, if it is still takeable. ONE conditional UPDATE, so exactly one process across
    gunicorn workers and the sweeps service builds it.

    The condition is the row's own `status`, re-read and re-judged by `claimable` immediately before
    the write; PostgREST gives no compare-and-set, so the window is small rather than zero and the
    stale-claim rule above is what makes a lost race harmless (the loser finds `building` and leaves
    it alone, and a build that truly died is reclaimed later).
    """
    row = read_job(client, org_id, key)
    if not claimable(row, now=_now()):
        return None
    try:
        (_table(client)
         .update({"status": "building", "claimed_at": _now().isoformat(), "error": None})
         .eq("org_id", org_id).eq("job_key", key)
         .eq("status", str(row.get("status"))).execute())
    except Exception as e:
        print(f"WARN month-review-build could not claim ({org_id} {key}): {e}")
        return None
    return read_job(client, org_id, key)


def finish(client, org_id, key, pack, *, build_seconds=None):
    try:
        (_table(client)
         .update({"status": "ready", "pack": pack, "built_at": _now().isoformat(),
                  "build_seconds": (round(float(build_seconds), 1)
                                    if build_seconds is not None else None),
                  "error": None})
         .eq("org_id", org_id).eq("job_key", key).execute())
        return True
    except Exception as e:
        print(f"WARN month-review-build could not store pack ({org_id} {key}): {e}")
        return False


def fail(client, org_id, key, why):
    """Record WHY, because a download that waits for ever on a job that already failed is the worst
    of both outcomes."""
    try:
        (_table(client)
         .update({"status": "failed", "error": str(why)[:400],
                  "built_at": _now().isoformat()})
         .eq("org_id", org_id).eq("job_key", key).execute())
        return True
    except Exception as e:
        print(f"WARN month-review-build could not record a failure ({org_id} {key}): {e}")
        return False


def pending(client, limit=50):
    """The unfinished rows, every tenant — the poller's scan. This is the one read here that is NOT
    org-scoped, for the same reason `auto_calc`'s is not: there is no caller whose org could scope
    it. It reads only the queue's own columns and never a figure, and each job is then built with
    the SCOPE THE REQUEST STORED, so nothing here can widen what a document covers."""
    try:
        res = (_table(client).select("org_id,job_key,status,requested_at,claimed_at,period,months,scope")
               .in_("status", ["queued", "building"])
               .order("requested_at", desc=False).limit(limit).execute())
        return list(getattr(res, "data", None) or [])
    except Exception as e:
        print(f"WARN month-review-build queue scan failed: {e}")
        return []


def run_due(client, builder, *, limit=4):
    """Build what is waiting, oldest first. NEVER raises: one tenant's failure cannot stop another's
    document, and a poller that dies silently is the defect this platform has already paid for.

    `builder(client, org_id, scope) -> pack` is injected, so this module imports no router and the
    queue can be exercised without one.
    """
    done = []
    for row in build_order(pending(client), now=_now())[:limit]:
        org_id, key = row.get("org_id"), row.get("job_key")
        if not org_id or not key:
            continue
        if claim(client, org_id, key) is None:
            continue
        started = time.monotonic()
        try:
            pack = builder(client, org_id, dict(row.get("scope") or {}))
            if not pack:
                raise ValueError("the pack came back empty")
            finish(client, org_id, key, pack, build_seconds=time.monotonic() - started)
            done.append((key, "ready"))
        except Exception as e:
            fail(client, org_id, key, f"{type(e).__name__}: {e}")
            done.append((key, "failed"))
    return done


_POLLER = {"pid": None, "thread": None}
_POLLER_LOCK = threading.Lock()


def start_poller(client_factory=None, builder=None):
    """Start this process's build poller (app startup). Idempotent per process;
    `MONTH_REVIEW_POLLER=0` disables it (a harness, a one-off script). A request queued before a
    restart is picked up by the next boot's poller — which is also why a died-mid-build row must
    become claimable again rather than staying `building` for ever."""
    if str(os.environ.get("MONTH_REVIEW_POLLER", "1")).strip().lower() in ("0", "false", "no", "off"):
        return "disabled (MONTH_REVIEW_POLLER=0)"
    with _POLLER_LOCK:
        t = _POLLER["thread"]
        if _POLLER["pid"] == os.getpid() and t is not None and t.is_alive():
            return "already running"
        if client_factory is None:
            from app.core.database import get_supabase as client_factory
        if builder is None:
            builder = _default_builder
        t = threading.Thread(target=_poll_loop, args=(client_factory, builder),
                             name="month-review-build", daemon=True)
        t.start()
        _POLLER.update(pid=os.getpid(), thread=t)
    return f"started (every {POLL_SECONDS}s)"


def _poll_loop(client_factory, builder):
    from app.core.db_resilience import long_running   # late: this module imports no router
    while True:
        try:
            # A PACK BUILD IS 267 SECONDS OF LEGITIMATE WORK off the request, so its round trips
            # may wait the long budget rather than the interactive one (§CORE-74.7). Declared
            # inside the THREAD, because a ContextVar is deliberately not inherited. `run_due`
            # itself does NOT declare it, so the `/run-due` cron entrypoint keeps the interactive
            # budget — a worker is counting down there.
            with long_running("month-review build poller tick"):
                run_due(client_factory(), builder)
        except Exception as e:      # a poller that dies silently is the defect; log and go on
            print(f"WARN month-review build poller tick failed: {e}")
        time.sleep(POLL_SECONDS)


def _default_builder(client, org_id, scope):
    """Build the pack the stored SCOPE describes, with NO request budget — that is the whole point of
    being off the request. Imported late so this module stays importable without the router.

    `only_markets` is the EFFECTIVE market set the requesting caller was bounded to, stored at
    request time: the job is built for the scope the server resolved then, never for a wider one, so
    a queue row can never become a way around the bound (§COMMCALC-103.4).
    """
    from app.modules.commcalc.router import _month_review_pack, _month_review_partial
    months = [str(m) for m in (scope.get("months") or [])]
    eff = scope.get("effective_markets")
    return _month_review_pack(
        client, org_id, "", months,
        stores=",".join(scope.get("stores") or []),
        markets=",".join(eff or []),
        only_markets=(None if scope.get("unbounded") else list(eff or [])),
        carrier=str(scope.get("carrier") or ""),
        with_pl=bool(scope.get("with_pl", True)),
        pl_months=",".join(months),          # every month: there is no request to time out
        partial_months=_month_review_partial(months),
        budget_s=None,                       # OFF THE REQUEST: no budget applies
    )
