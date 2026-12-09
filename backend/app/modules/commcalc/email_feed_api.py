"""THE ENDPOINTS for "getting a report emailed in and measured", as a guided flow (§COMMCALC-07.8).

The owner, 2026-12-03: *"give me the steps how i can do this myself in metrics pro rather than youy
setting it for me , - then make these steps as a work flow in metrics pro in the integrations and
uploads unless it is already there since there are a lot of confusion in that module"*.

ONE REPORT IS THE SUBJECT, which is what makes the module navigable: Integrations & Uploads is
organised by MECHANISM today — a mailbox here, a filename rule there, a column map on a third
screen, the measured categories in another module entirely — so somebody who wants one report
measured must know which six screens to visit, in what order, and nothing says how far they got.
This board asks that question per report.

EVERY DECISION ALREADY LIVES IN A PURE MODULE AND IS DEREFERENCED HERE, never re-derived:

    the rail, lamps, resume, progress        `core/guided_workflow`           (§CORE-51)
    Back and Next on each step screen        `core/workflow_index`            (§CORE-54)
    what the seven steps mean                `commcalc/email_feed_flow`       (§COMMCALC-07.8)
    which reports a source declares          `commcalc/report_declaration`    (§COMMCALC-48)
    is this mapping usable at all            `commcalc/pos_report_feed`       (§COMMCALC-07.7)
    is the mailbox connected                 the Integrations hub's OWN probe spec, read from
                                             `_INTEGRATIONS_CATALOG` so the hub and this board
                                             cannot disagree about the word
    what a declared category IS              `closing/metric_catalog`
    which source answers the daily figures   `commcalc/metric_authority`      (§COMMCALC-07)

So this file is I/O and HTTP shape, and NOTHING here writes. Every step's link is the screen that
already does that work — a flow that typed one of these facts again would be a second writer for a
row that already has one, and "resume where you left off" needs no saved draft when the state IS
the data.

THE TENANT'S OWN WORDS ARE READ PER ORG (owner 2026-10-30). The declared categories come from THIS
org's `closing_count_field_def`, and a tenant that has declared none is told so — the flow refuses
to judge a column against another tenant's vocabulary, and this surface reports the refusal rather
than rendering an empty board that reads like "nothing to do".

DEGRADES BY NAME, NEVER 500s. Each read reports itself in `blockers`, because "we could not look"
and "there is nothing set up" must never print the same.

Proof: `backend/harness_email_feed_flow.py` (DB-free) + `backend/tests/unit/test_email_feed_flow.py`
+ `backend/tests/integration/test_email_feed_workflow_endpoint.py`.
"""
from datetime import date, datetime, timezone

from fastapi import APIRouter, Header, HTTPException, Response

from app.core.database import get_supabase
from app.modules.closing import metric_catalog as _mc
from app.modules.commcalc import email_feed_flow as _flow
from app.modules.commcalc import metric_authority as _ma
from app.modules.commcalc import pos_report_feed as _feed
from app.modules.commcalc import pos_report_sweep as _sweep
from app.modules.commcalc import report_declaration as _rd
from app.modules.core import guided_workflow as gw
from app.modules.core import workflow_index as _wi

router = APIRouter()

ORG_ID = "00000000-0000-0000-0000-000000000001"

#: The connector KIND whose reports this flow is about — DEREFERENCED from the sweep that owns the
#: word, never spelled here. The processor word, never a vendor's name (RULE TWO): any tenant's
#: back-office report feed is one of these sources.
PROCESSOR = _sweep.CONNECTOR

#: THE READER'S OWN RULES, handed to the flow. `email_feed_flow` requires these rather than
#: defaulting, so no second copy of "is this mapping usable" can exist (§COMMCALC-07.8).
READER = {"resolve": _feed.resolve_metric_columns, "measure_for": _feed._measure_for,
          "match": _feed.match_metric}


def sb():
    return get_supabase()


def _s(v) -> str:
    return str(v or "").strip()


def _rows(table, select, org_id, blockers, *, schema="commcalc", limit=None, **eqs):
    """A failed read is REPORTED, never silently empty (`gw.read_failed`)."""
    try:
        q = sb().schema(schema).table(table).select(select).eq("org_id", org_id)
        for k, v in eqs.items():
            q = q.eq(k, v)
        if limit:
            q = q.limit(limit)
        return q.execute().data or []
    except Exception as e:
        blockers.append(gw.read_failed(table, e))
        return []


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE ORGANISATION'S OWN DECLARATIONS
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def _declarations(org_id, blockers) -> dict:
    """What THIS org says it measures, and which source answers the daily figures.

    `categories` is the tenant's own vocabulary and is passed to the flow as a REQUIRED argument —
    there is no house list behind it, which is the 2026-10-30 rule in the place it matters: a report
    judged against another tenant's category words reads as "nothing identified" while looking fine.
    """
    defs = _rows("closing_count_field_def", "*", org_id, blockers)
    try:
        catalog = _mc.build([d for d in defs if d.get("is_active") is not False])
    except Exception as e:
        blockers.append(gw.read_failed("closing_count_field_def", e))
        catalog = []
    # THROUGH `_rows`, LIKE EVERY OTHER READ IN THIS FILE (security pass 2026-12-03, §CORE-66).
    # This was the one org-scoped read written inline, and the pass proved it was the one whose
    # scoping nothing asserted: deleting `.eq("org_id", …)` from `_rows` failed 10 tests, while
    # deleting it from THIS line left every test passing. A filter no test holds in place is a
    # filter a refactor removes — and what it reads is a declaration, which is exactly the kind of
    # thing the 2026-10-30 rule says must not be reachable across tenants. One door, one filter.
    #
    # The failure is still told apart from the absence: `_rows` reports a failed read as a blocker,
    # and this function separately records `metric_authority_unavailable` when the column does not
    # exist on a database the owner has not migrated, because "nothing declared" is today's honest
    # answer for every tenant and a surface must be able to tell it from a tenant that chose.
    _before = len(blockers)
    rows = _rows("commission_org_config", "declared_metric_authority", org_id, blockers, limit=1)
    missing = len(blockers) > _before
    if missing:
        # The read did not happen, so it is not an answer. Drop the generic blocker and let the
        # named pair below carry it: `_describe_one` turns that into words a person can act on.
        del blockers[_before:]
    authority = _s((rows[0] if rows else {}).get("declared_metric_authority"))
    return {"categories": list(catalog),
            "metric_authority": authority or _ma.SOURCE_DEFAULT,
            "metric_authority_declared": bool(authority),
            "metric_authority_unavailable": missing}


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE FACTS, read ONCE for the whole board
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def _mailbox_probe(org_id) -> str:
    """The Integrations hub's OWN verdict on the inbox, asked rather than re-derived.

    The probe spec is READ out of the hub's catalogue by its key, so this board and the hub cannot
    come to disagree about whether a mailbox is connected — which is exactly the sibling-derivation
    the index rules forbid, and it would be invisible here: two screens, two green ticks, one wrong.
    """
    from app.modules.commcalc import router as _rtr          # late: router imports this module
    spec = None
    for group in getattr(_rtr, "_INTEGRATIONS_CATALOG", ()) or ():
        for item in group.get("items") or ():
            if _s(item.get("key")) == "email":
                spec = item.get("probe")
    return _rtr._integration_probe(sb(), org_id, spec) if spec else _flow.PROBE_NOT_STARTED


def _mailboxes(org_id, blockers) -> list:
    return _rows("email_sweep_config",
                 "account,label,imap_host,username,enabled,patterns,last_status,last_run_at",
                 org_id, blockers)


def _mailbox_facts(org_id, blockers) -> dict:
    """One mailbox fact for the flow, plus every filename rule any mailbox declares.

    THE PROBE WORD IS THE HUB'S. What is added here is the mailbox row's own account fields and the
    last run's own sentence, because a failing fetch must be repeated in the words the sweep wrote
    rather than summarised into something vaguer.
    """
    rows = _mailboxes(org_id, blockers)
    probe = _mailbox_probe(org_id)
    live = [r for r in rows if r.get("enabled")] or rows
    first = live[0] if live else {}
    last = _s(first.get("last_status"))
    rules = []
    for r in rows:
        for p in (r.get("patterns") or ()):
            if isinstance(p, dict) and _s(p.get("pattern")):
                rules.append({"pattern": _s(p.get("pattern")),
                              "upload_type": _s(p.get("upload_type") or p.get("type")),
                              "auto": p.get("auto") is not False,
                              "account": _s(r.get("account"))})
    return {"mailbox": {"probe": probe, "host": _s(first.get("imap_host")),
                        "account": _s(first.get("username")) or _s(first.get("account")),
                        "enabled": bool(first.get("enabled")), "last_status": last,
                        # AN UNKNOWN RESULT IS NOT A FAILURE. `last_ok` is None when the mailbox has
                        # never run, so the flow reports "not run yet" rather than inventing a fault.
                        "last_ok": None if not last else not _looks_failed(last)},
            "rules": rules, "mailbox_count": len(rows)}


#: The words a sweep's own status line uses when it did not get in. Spelled here only to decide
#: whether to REPEAT the line as a fault; the line itself is never rewritten.
_FAIL_WORDS = ("fail", "error", "refused", "rejected", "denied", "timeout", "unauthor",
               "invalid", "could not", "no such")


def _looks_failed(line) -> bool:
    low = _s(line).lower()
    return any(w in low for w in _FAIL_WORDS)


def _sources(org_id, blockers) -> list:
    return _rows("data_source",
                 "id,label,processor,portal_url,portal_reports,portal_calibration,account_id",
                 org_id, blockers, processor=PROCESSOR)


def _arrivals(org_id, blockers, *, today=None) -> dict:
    """`{(source_id, report_key): {rows, last_date, last_seen_days}}` — the figures themselves.

    JUDGED ON THE FIGURES, not on a sweep's status: §19.19's lesson is that a sweep's status is not
    a reliable record of what it did. The run's own sentence is reported BESIDE the count, never
    instead of it.
    """
    rows = _rows("portal_metric_day", "source_id,report_key,business_date", org_id, blockers)
    out = {}
    for r in rows:
        key = (_s(r.get("source_id")), _s(r.get("report_key")))
        day = _s(r.get("business_date"))[:10]
        cur = out.setdefault(key, {"rows": 0, "last_date": ""})
        cur["rows"] += 1
        if day > cur["last_date"]:
            cur["last_date"] = day
    ref = today or datetime.now(timezone.utc).date()
    for cur in out.values():
        try:
            cur["last_seen_days"] = (ref - date.fromisoformat(cur["last_date"])).days
        except Exception:
            cur["last_seen_days"] = None
    return out


def _facts_for(src, report, *, mb, arrivals, declared_reports) -> dict:
    """One report's facts, in the shape `email_feed_flow` takes."""
    key = _s(report.get("key"))
    cal = {"column_bindings": report.get("column_bindings") or {},
           "metric_columns": report.get("metric_columns") or []}
    return {"report_key": key, "report_label": _s(report.get("label")) or key,
            "mailbox": mb["mailbox"], "rules": mb["rules"],
            "source": {"id": _s(src.get("id")), "label": _s(src.get("label")),
                       "processor": _s(src.get("processor")),
                       "report_keys": declared_reports},
            "calibration": cal,
            # THE SAMPLE HEADER IS NOT READ HERE. Whether a declared column exists on the FILE is a
            # fact about a file nobody has delivered yet; the flow reports "not checked" rather than
            # agreement, and the delivered-file door on the report's own row answers it for real.
            "header": None,
            "arrival": arrivals.get((_s(src.get("id")), key)) or {"rows": 0}}


def _assemble(org_id, *, today=None) -> dict:
    blockers = []
    decl = _declarations(org_id, blockers)
    mb = _mailbox_facts(org_id, blockers)
    arrivals = _arrivals(org_id, blockers, today=today)
    reports = []
    for src in _sources(org_id, blockers):
        try:
            declared = _rd.rows(src)
        except Exception as e:
            blockers.append(gw.read_failed("data_source.portal_reports", e))
            continue
        keys = [_s(r.get("key")) for r in declared if _s(r.get("key"))]
        for r in declared:
            reports.append((src, r, keys))
    return {"declared": decl, "mailbox": mb, "arrivals": arrivals, "reports": reports,
            "blockers": blockers}


def _describe_one(decl, src, report, keys, mb, arrivals):
    facts = _facts_for(src, report, mb=mb, arrivals=arrivals, declared_reports=keys)
    try:
        row = _flow.describe(decl, facts, **READER)
    except ValueError as e:
        # THE FLOW REFUSES RATHER THAN GUESSING (a tenant with no declared categories). Report it
        # against the report instead of dropping the row off the board, which would read as "there
        # is nothing to set up".
        return {"source_id": _s(src.get("id")), "source_label": _s(src.get("label")),
                "report_key": _s(report.get("key")),
                "report_label": _s(report.get("label")) or _s(report.get("key")),
                "status": gw.NEEDS_INPUT, "label": gw.LABELS[gw.NEEDS_INPUT],
                "resume": None, "resume_title": "", "blocking": (), "steps": [],
                "refused": str(e)}
    row["pull"] = report.get("pull") is not False
    row["target"] = _s(report.get("target"))
    return row


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE BOARD
# ══════════════════════════════════════════════════════════════════════════════════════════════════
@router.get("/email-feed-workflow")
def email_feed_workflow_board(status: str = None, org_id: str = ORG_ID,
                              authorization: str = Header(default=""),
                              response: Response = None):
    """Every report this company expects by email, and where each one picks up.

    A COMPANY THAT HAS DECLARED NOTHING GETS WORDS, NOT AN EMPTY BOARD. With no `pos_report` source
    there is no report to show — and the payload says which of the two reasons that is (`sources`
    is zero), plus the first step's own address, because an empty screen offering no next action is
    the confusion this flow was asked to remove.
    """
    require_org(org_id)
    a = _assemble(org_id)
    decl, mb = a["declared"], a["mailbox"]
    rows = [_describe_one(decl, src, r, keys, mb, a["arrivals"]) for src, r, keys in a["reports"]]
    if status:
        want = {x.strip() for x in str(status).split(",") if x.strip()}
        rows = [r for r in rows if r.get("status") in want]
    rows.sort(key=lambda r: (r.get("status") == gw.DONE, _s(r.get("source_label")).casefold(),
                             _s(r.get("report_label")).casefold()))
    described = [r for r in rows if r.get("steps")]

    # THE STEP LIST AND ITS LINKS come from the one workflow index (§CORE-54), so each link carries
    # which step it is and the screen it opens can offer Back and Next.
    try:
        step_rows = _wi.step_rows("email_feed_setup", _flow.steps(decl))
    except ValueError:
        # The flow refuses without the org's categories. The RAIL is still the product's structure,
        # so it is served from the index's own tenant-independent catalogue — an absent declaration
        # must never remove the way out (§CORE-54).
        step_rows = (_wi.workflow("email_feed_setup") or {}).get("steps") or []
        step_rows = _wi.step_rows("email_feed_setup", step_rows)

    if response is not None:
        response.headers["Cache-Control"] = "no-store"
    return {"ready": not a["blockers"],
            "declared": {"categories": len(decl["categories"]),
                         "metric_authority": decl["metric_authority"],
                         "metric_authority_label": _ma.SOURCE_LABELS.get(
                             decl["metric_authority"], decl["metric_authority"]),
                         "metric_authority_declared": decl["metric_authority_declared"],
                         "metric_authority_unavailable": decl["metric_authority_unavailable"]},
            "mailboxes": mb["mailbox_count"],
            "mailbox_probe": mb["mailbox"]["probe"],
            "sources": len({_s(s.get("id")) for s, _r, _k in a["reports"]}),
            "steps": step_rows,
            "statuses": [{"key": s, "label": gw.LABELS[s]} for s in gw.STATUSES],
            "summary": _flow.summarize(described),
            "rows": rows,
            "blockers": a["blockers"]}


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# ONE REPORT — the rail, and the door for each step
# ══════════════════════════════════════════════════════════════════════════════════════════════════
@router.get("/email-feed-workflow/{source_id}/{report_key}")
def email_feed_workflow_one(source_id: str, report_key: str, org_id: str = ORG_ID,
                            authorization: str = Header(default=""),
                            response: Response = None):
    """One report's seven steps, what each is waiting on, and where to go and do it."""
    require_org(org_id)
    a = _assemble(org_id)
    want_src, want_key = _s(source_id), _s(report_key)
    for src, r, keys in a["reports"]:
        if _s(src.get("id")) != want_src or _s(r.get("key")) != want_key:
            continue
        out = _describe_one(a["declared"], src, r, keys, a["mailbox"], a["arrivals"])
        out["blockers"] = a["blockers"]
        out["board"] = (_wi.workflow("email_feed_setup") or {}).get("board")
        if response is not None:
            response.headers["Cache-Control"] = "no-store"
        return out
    raise HTTPException(404, "That report is not declared on that source for this company.")


def require_org(org_id: str):
    if not org_id:
        raise HTTPException(400, "org_id required")
