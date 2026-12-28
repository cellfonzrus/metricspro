"""THE ENDPOINT for "what reports arrived, and can anybody see them" (index §COMMCALC-107).

The owner, 2026-12-07: *"kpi reports are ingested in emails , how to see them in the portal , create a
proper workflow ot see the new reports ingested and make them useful"*.

ONE ARRIVAL IS THE SUBJECT. Every surface that existed answered a different question:
`/admin/import-health` asks *"is each feed this company expects overdue"*, the per-mailbox history on
Email Imports asks *"what did THIS inbox do"*, and the sweep's status line asks *"how did the last
run go"*. None of them answers the question somebody actually has when a report is emailed in —
*"did today's file arrive, and where do I look at the numbers"* — and the production measurement that
started this work found a tenant's KPI report landing daily into a landing nothing reads, with every
one of those three surfaces green. See §COMMCALC-107.

EVERY FACT IS READ FROM ITS OWN HOME, never re-derived here:

    what arrived, when, through which door   `commcalc.upload_trace` (mig 202) — the ONE ingest
                                             journal every door writes (`commcalc/ingest_record`)
    what the journal row means               `commcalc/report_arrival.classify` / `tally`
    will any report read that landing        `data_lineage_registry.reader_reach`
    where those figures are displayed        `data_lineage_registry.reader_surface`
    is this sheet captured-only for THIS org `report_definitions` + the custom binding sentinel,
                                             dereferenced from `router` (its one home)
    which report a key IS, in words          this org's `report_definitions.label`

NO SECOND JOURNAL AND NO SECOND FRESHNESS MATHS. This endpoint adds no table, writes nothing, and
derives no freshness verdict of its own — "is a feed overdue" stays with `core/import_health`, which
this board links to rather than answering again.

MULTI-TENANT (project rule 2026-10-30). Every read is filtered by the `org_id` the middleware
resolved, and the integration tests arm each filter by deleting it. A tenant's REPORT NAMES and
mailbox vocabulary are its own: a report key this org has not declared is reported by its key and
never labelled from another tenant's declaration.

Proof: `backend/harness_report_arrivals.py` ·
`backend/tests/unit/test_an_arrival_that_reaches_no_report_says_so.py` ·
`backend/tests/integration/test_report_arrivals_endpoint.py`.
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Header, Response

from app.core.database import get_supabase
from app.modules.commcalc import data_lineage_registry as _lineage
from app.modules.commcalc import capture_readers as _capture
from app.modules.commcalc import report_arrival as _ra

router = APIRouter()

ORG_ID = "00000000-0000-0000-0000-000000000001"

#: The look-back the board opens on, and the most it will serve. A journal read is cheap but
#: unbounded is how a board becomes a table scan.
DEFAULT_DAYS = 14
MAX_DAYS = 120
#: A ceiling on rows, so one tenant's hourly sweep cannot make this payload unbounded.
MAX_ROWS = 2000

#: Where a person goes to fix each door. The FIX link, as import health already words it — this
#: board's own contribution is the VIEW link beside it.
DOOR_FIX = {
    "email_sweep": ("/commcalc/email-imports", "Email Imports"),
    "ftp_sweep": ("/commcalc/ftp-imports", "FTP Imports"),
}
DOOR_FIX_DEFAULT = ("/commcalc/upload", "Uploads")

#: Plain words for the door a row came through. `upload_trace.source` is the writer's own tag.
DOOR_LABELS = {
    "email_sweep": "Email", "ftp_sweep": "FTP", "manual": "Uploaded by hand",
    "onboarding-import": "Onboarding import", "onboarding-intake": "Onboarding intake",
    "ledger-import": "Ledger import", "portal_sweep": "Portal pull",
}


def sb():
    return get_supabase()


def _s(v) -> str:
    return str(v or "").strip()


def _rows(table, select, org_id, problems, *, schema="commcalc", limit=None, order=None, **gte):
    """A failed read is REPORTED, never silently empty — "we could not look" is not "nothing here"."""
    try:
        q = sb().schema(schema).table(table).select(select).eq("org_id", org_id)
        for k, v in gte.items():
            q = q.gte(k, v)
        if order:
            q = q.order(order, desc=True)
        if limit:
            q = q.limit(limit)
        return q.execute().data or []
    except Exception as e:
        problems.append({"read": "%s.%s" % (schema, table), "error": str(e)[:300]})
        return []


def _declared_reports(org_id, problems) -> dict:
    """THIS org's own report declarations: `{report_key: {label, capture_only}}`.

    `capture_only` is the per-org fact `report_arrival.destination` refuses without: the sheet is
    captured as text (`upload_endpoint == 'custom'` or the catch-all target table — the test
    `router._custom_report_def` applies, dereferenced from its one home) AND this organisation has
    bound it to no dataset. A bound sheet's rows flow on into a real dataset, so it is not
    capture-only even though it arrived as a custom sheet.
    """
    from app.modules.commcalc import router as _rtr   # late: router mounts this module

    defs = _rows("report_definitions", "report_key,label,target_table,upload_endpoint",
                 org_id, problems)
    maps = _rows("column_mapping", "report_key,target_field,source_header,is_active",
                 org_id, problems)
    bound = {_s(m.get("report_key")) for m in maps
             if _s(m.get("target_field")) == _rtr.CUSTOM_BINDING_SENTINEL
             and _s(m.get("source_header")) and m.get("is_active") is not False}
    out = {}
    for d in defs:
        key = _s(d.get("report_key"))
        if not key:
            continue
        captured = (_s(d.get("upload_endpoint")) == "custom"
                    or _s(d.get("target_table")) == _rtr.CUSTOM_IMPORT_TABLE)
        out[key] = {"label": _s(d.get("label")) or key,
                    "capture_only": bool(captured and key not in bound),
                    "captured": bool(captured)}
    return out


def _dataset_registry(org_id, problems):
    """THIS org's resolved custom-report dataset registry — the declarations that say which captured
    sheets a report reads (§COMMCALC-143). Asked of the ONE home the Custom Report screen itself
    resolves through, so the board and the builder can never disagree about what is readable. A read
    that fails is REPORTED and yields the code defaults' registry only when it was never reached —
    here, a failure is reported and an EMPTY registry returned, because claiming a reader we could
    not confirm is the defect this fixes in the other direction."""
    from app.modules.commcalc import router as _rtr   # late: router mounts this module
    try:
        reg, _present = _rtr._cr_registry(sb(), org_id)
        return reg or []
    except Exception as e:
        problems.append({"read": "custom-report dataset registry", "error": str(e)[:300]})
        return []


def _arrival_row(trace, declared, registry) -> dict:
    """One journal row as the board shows it, with its destination verdict attached."""
    key = _s(trace.get("upload_type"))
    decl = declared.get(key)
    table = _s(trace.get("target_table"))
    # A captured sheet writes no target table on its trace row (the capture is keyed by report, not
    # by a per-report table), so the catch-all IS its landing. Asked of the one home, not spelled.
    if not table and decl and decl.get("captured"):
        from app.modules.commcalc import router as _rtr
        table = _rtr.CUSTOM_IMPORT_TABLE
    # A report THIS org has not declared gets no label from anywhere else (owner 2026-10-30): its
    # key is what we know, and borrowing another tenant's or another report's words is the class of
    # defect that makes a wrong answer look like a right one.
    dest = _ra.destination(
        table=table, report_key=key,
        reach=_lineage.reader_reach(table),
        surface=_lineage.reader_surface(table),
        # `capture_only` is FALSE, not None, for a report this org has not declared as a custom
        # sheet: the question was asked of the org and the answer is "this is not a captured sheet".
        capture_only=bool(decl["capture_only"]) if decl else False,
        # WHETHER A REPORT READS THIS CAPTURED SHEET — asked, never assumed (§COMMCALC-143). The
        # board used to answer "no report reads it" from the binding alone, while the Activations
        # report was reading those very rows out of the capture.
        capture_readers=_capture.capture_reading_reports(key, registry=registry))
    state = _ra.row_state(trace)
    door = _s(trace.get("source")) or "manual"
    fix_href, fix_label = DOOR_FIX.get(door, DOOR_FIX_DEFAULT)
    return {
        "at": _s(trace.get("created_at")),
        "door": door,
        "door_label": DOOR_LABELS.get(door, door.replace("_", " ").replace("-", " ") or "Unknown"),
        "report_key": key,
        "report_label": (decl or {}).get("label") or key,
        "declared": bool(decl),
        "filename": _s(trace.get("filename")),
        "table": table,
        "rows_in": trace.get("rows_in"),
        "rows_saved": trace.get("rows_saved"),
        "state": state,
        "state_label": _ra.LABELS[state],
        "detail": _ra.row_detail(trace),
        "destination": dest["state"],
        "destination_label": dest["label"],
        "view_href": dest["href"],
        "view_label": dest["href_label"],
        "advice": dest["advice"],
        "fix_href": fix_href,
        "fix_label": fix_label,
    }


@router.get("/report-arrivals")
def report_arrivals(days: int = DEFAULT_DAYS, org_id: str = ORG_ID,
                    authorization: str = Header(default=""),
                    response: Response = None):
    """Every report that ARRIVED in the look-back window, and where each one can be seen.

    The payload answers three things a person asks in this order: what came in (and when, and
    through which door), whether it landed cleanly, and whether anybody can read it. The third is
    the one nothing answered before, and the honest states it can take — *captured only*, *no
    report reads this landing*, *not measured* — are reported rather than rounded up to a tick.
    """
    # SAME AUDIENCE AS THE REST OF THIS SURFACE (§COMMCALC-96): the right that answers "may you
    # change this import channel" is the right that answers "may you see it". This board names the
    # attachments a tenant's mailbox received and the reports they were filed as, so it is gated on
    # the import channel's own gate — fail-closed — and `/report-arrivals` is a SURFACE_MARKER in
    # `import_authority`, so the lock fails the build if that gate is ever taken off.
    from app.modules.commcalc.router import require_org, _require_import_admin   # late: router mounts this
    _require_import_admin(authorization, org_id)
    require_org(org_id)
    try:
        look = max(1, min(int(days or DEFAULT_DAYS), MAX_DAYS))
    except (TypeError, ValueError):
        look = DEFAULT_DAYS
    since = (datetime.now(timezone.utc) - timedelta(days=look)).isoformat()

    problems = []
    declared = _declared_reports(org_id, problems)
    traces = _rows("upload_trace",
                   "created_at,source,filename,upload_type,target_table,rows_in,rows_saved,"
                   "status,note,error,skipped",
                   org_id, problems, limit=MAX_ROWS, order="created_at", created_at=since)
    registry = _dataset_registry(org_id, problems)
    rows = [_arrival_row(t, declared, registry) for t in traces]

    if response is not None:
        response.headers["Cache-Control"] = "no-store"
    unreadable = [r for r in rows
                  if r["destination"] in (_ra.DEST_CAPTURED_ONLY, _ra.DEST_NO_READER)]
    return {
        "ok": not problems,
        "days": look,
        "rows": rows,
        # The tally is the ONE classifier's, so this board and the per-mailbox health screen can
        # never disagree about what a journal row meant.
        "states": _ra.tally(traces),
        "state_labels": dict(_ra.LABELS),
        "destination_labels": dict(_ra.DEST_LABELS),
        # THE HEADLINE THIS BOARD EXISTS FOR: arrivals whose figures reach no report. Reported as a
        # count AND as the rows themselves, because a count with no list is not actionable.
        "unreadable": len(unreadable),
        "unreadable_keys": sorted({r["report_key"] for r in unreadable if r["report_key"]}),
        "declared_reports": len(declared),
        "truncated": len(traces) >= MAX_ROWS,
        "problems": problems,
        # Where "is this feed overdue" is answered. Linked, never answered again here.
        "freshness_href": "/admin/import-health",
    }
