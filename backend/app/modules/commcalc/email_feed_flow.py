"""GETTING A REPORT EMAILED IN AND MEASURED, AS A FLOW SOMEBODY CAN LEAVE HALFWAY (§COMMCALC-07.8).

The owner, 2026-12-03, verbatim: *"daily sales and kpi will be measured for vzone from the attached
reprort … will be sent to email and the platform will fecth from the email, give me the steps how i
can do this myself in metrics pro rather than youy setting it for me , - then make these steps as a
work flow in metrics pro in the integrations and uploads unless it is already there since there are
a lot of confusion in that module"*.

THE SUBJECT OF ONE RUN IS **ONE REPORT ON ONE SOURCE** — not "the mailbox", and not "the tenant".
That is the whole reason the module is confusing today: every surface in it is organised by
MECHANISM (a mailbox here, a filename rule there, a column map somewhere else, the categories in a
different module entirely), so a person who wants one report measured has to know which six screens
to visit and in what order, and nothing anywhere says how far they got. A report is what they are
actually trying to achieve, so a report is what has a status.

SEVEN STEPS, in the order the work can actually be done in:

    1 mailbox     Connect the inbox              where the report arrives
    2 source      Say where it comes from        the report declared on a login/source row
    3 rule        Say which attachment it is     the filename rule that routes it
    4 categories  Say what you want measured     the tenant's own declared categories
    5 columns     Map the report's columns       which column is the day, the person, each measure
    6 arrival     Check it actually arrived      rows landed, and when
    7 authority   Let the daily numbers use it   the declared metric authority

THIS FLOW WRITES NOTHING, and that is the design — the same posture as §STOREOPS-14/15/16. Every
step is a READ of state the platform already holds plus the address of the screen that already does
that work. Each of those facts has exactly one writer today; a wizard that typed them again would be
a second writer for every one of them, which is the sibling derivation the index rules forbid. And
"resume where you left off" needs no saved draft when the state IS the data.

WHAT IS ALREADY TRUE, AND SO IS NOT REBUILT HERE (the duplicate-check build gate)
  · the rail, the lamps, the resume and the progress count → `core/guided_workflow` (§CORE-51),
    dereferenced. This module decides no status word and no ordering rule of its own;
  · Back and Next on every step screen → `core/workflow_index` (§CORE-54). This flow is one row
    there, and its board hands out that index's own links;
  · "is this integration connected" → `commcalc/router.integration_probe_status`, the Integrations
    hub's OWN probe (§COMMCALC-07.8), ASKED here rather than re-derived, so the hub and this flow can
    never disagree about whether the mailbox is connected;
  · "which of this export's columns did the tenant declare, and can they be honoured" →
    `pos_report_feed.resolve_metric_columns` / `_measure_for` (§COMMCALC-07.7), ASKED, so the step
    that says a column is ready and the reader that lands it answer by the same rule;
  · "which filename rule routes this attachment" → `ftp_sweep.match_upload_type`, the sweeps' own
    matcher, ASKED with the report's own key — never a second glob interpreter;
  · what a declared category IS → `closing/metric_catalog` through the caller.

THE TENANT'S OWN WORDS ARE A REQUIRED ARGUMENT (owner 2026-10-30). `declared["categories"]` has NO
house default: a caller that has not asked the organisation for its categories cannot answer whether
a column maps to one, and a tenant that has declared none is TOLD so rather than silently measured
against another tenant's vocabulary. This is the same rule §COMMCALC-07.7's `metric_columns` follows
one layer down, for the same reason — the 2026-10-30 class, where a report defaulted to the first
tenant's POS labels and told the second it had sold nothing.

PURE: no I/O, no database client, no framework import. The caller does the reads and hands facts in.
Proof: `backend/harness_email_feed_flow.py` (DB-free) + `backend/tests/unit/test_email_feed_flow.py`.
"""
from __future__ import annotations

from app.modules.core import guided_workflow as gw

# ── The step keys. Nothing outside this module spells one. ───────────────────────────────────────
STEP_MAILBOX = "mailbox"
STEP_SOURCE = "source"
STEP_RULE = "rule"
STEP_CATEGORIES = "categories"
STEP_COLUMNS = "columns"
STEP_ARRIVAL = "arrival"
STEP_AUTHORITY = "authority"

STEP_ORDER = (STEP_MAILBOX, STEP_SOURCE, STEP_RULE, STEP_CATEGORIES, STEP_COLUMNS, STEP_ARRIVAL,
              STEP_AUTHORITY)

#: The doors. Each is a screen that already exists and already does that step's work. Four of the
#: seven are the SAME screen, which is not a mistake and not something to spread out: that screen
#: already owns the mailbox, the source, the rules and the report's calibration, and a flow's job is
#: to say which part of it to do next — never to become a second place to do it.
SCREENS = {
    STEP_MAILBOX: "/commcalc/email-imports",
    STEP_SOURCE: "/commcalc/email-imports",
    STEP_RULE: "/commcalc/email-imports",
    STEP_CATEGORIES: "/closing/count-config",
    STEP_COLUMNS: "/commcalc/email-imports",
    STEP_ARRIVAL: "/commcalc/email-imports",
    STEP_AUTHORITY: "/commcalc/daily-incentive",
}

#: How recently a figure must have landed for the feed to count as arriving. A report emailed daily
#: that last landed a fortnight ago is not "connected" — it is a feed that stopped, which is the one
#: thing a green tick must never hide. A POLICY (a window), so a house default is legitimate here.
FRESH_DAYS = 3

#: The bindings a wide export cannot be read without: the day a figure belongs to, and who rang it.
#: `store_code` is deliberately NOT here — a single-store tenant's export carries no store column and
#: the source's own account id stands in for it (`store_code_default`), which is a real answer rather
#: than a missing one.
REQUIRED_BINDINGS = (("business_date", "the day"), ("employee", "the person"))


def _s(v) -> str:
    return str(v or "").strip()


def _declared(declared) -> dict:
    """Validate the organisation's declarations. `categories` is ITS OWN VOCABULARY and has no
    house default — see the header."""
    if not isinstance(declared, dict):
        raise ValueError("this flow needs the organisation's declarations (categories, policy)")
    if "categories" not in declared:
        raise ValueError(
            "declared['categories'] is required — a caller that has not asked this organisation "
            "for its own measured categories cannot answer whether a report column maps to one")
    cats = tuple(d for d in (declared.get("categories") or ()) if _s(d.get("key")))
    return {"categories": cats,
            "category_keys": {_s(c.get("key")) for c in cats},
            "metric_authority": _s(declared.get("metric_authority")).lower(),
            "authority_is_feed": _s(declared.get("metric_authority")).lower() == "feed"}


# ── The steps ────────────────────────────────────────────────────────────────────────────────────
def shape() -> tuple:
    """THE ONE DECLARATION of this flow's steps: their identity, order, titles and screens.

    Takes no arguments, like the other three flows' `shape()`, so `core/workflow_index` can read it
    without being handed a tenant's declarations — a tenant that has declared nothing must still be
    given Back and Next (§CORE-54).
    """
    return gw.declare([
        # A STEP SAYS WHAT IT ACHIEVES, NEVER WHICH CREDENTIAL IT DEMANDS (owner 2026-12-03,
        # §COMMCALC-07.8b), verbatim: *"i dont have the app password how else can we get this pdf
        # from the email imported in the app"*. These words used to read "and its app password", so
        # a tenant whose mailbox cannot mint one read the whole flow as closed. It never was: a
        # report's file has THREE doors here — the mail sweep, the FTP sweep, and the file door
        # `/commcalc/pos-report/upload`, which lands through the SAME `ingest_report` under the same
        # keys — and only the first needs a credential. Pinned by
        # `tests/unit/test_workflow_index.py` for EVERY step of EVERY workflow, not this one alone.
        gw.step(STEP_MAILBOX, "Say how the report gets here",
                why="The mailbox the report is emailed to — or upload the file yourself, which "
                    "lands it the same way and needs no mailbox sign-in.",
                screen=SCREENS[STEP_MAILBOX]),
        gw.step(STEP_SOURCE, "Say where the report comes from",
                why="Declare the report on a source, so its figures have somewhere to land.",
                depends_on=(STEP_MAILBOX,), screen=SCREENS[STEP_SOURCE]),
        gw.step(STEP_RULE, "Say which attachment it is",
                why="A filename rule, so the right attachment is routed to this report.",
                depends_on=(STEP_SOURCE,), screen=SCREENS[STEP_RULE]),
        gw.step(STEP_CATEGORIES, "Say what you want measured",
                why="Your own categories — the figures the report is read for.",
                screen=SCREENS[STEP_CATEGORIES]),
        gw.step(STEP_COLUMNS, "Map the report's columns",
                why="Which column is the day, which is the person, and which holds each measure.",
                depends_on=(STEP_SOURCE, STEP_CATEGORIES), screen=SCREENS[STEP_COLUMNS]),
        gw.step(STEP_ARRIVAL, "Check it arrived",
                why="Figures actually landed, and recently enough to be today's answer.",
                depends_on=(STEP_RULE, STEP_COLUMNS), screen=SCREENS[STEP_ARRIVAL]),
        # SKIPPABLE ON PURPOSE. A tenant may want the feed only to COMPARE against what its reps
        # declare — which is what §COMMCALC-07's pair exists for — and switching the authority is a
        # decision about what PAYS. A flow must not imply that a tenant has to make that switch to
        # have finished setting a feed up.
        gw.step(STEP_AUTHORITY, "Let the daily numbers use it",
                why="Optional: make this feed the authority for the daily figures, not just a check.",
                required=False, depends_on=(STEP_ARRIVAL,), screen=SCREENS[STEP_AUTHORITY]),
    ])


def steps(declared) -> tuple:
    """The seven steps, validated and frozen by the shared home. `declared` is validated here too,
    so a caller cannot reach the rail without having asked the organisation for its vocabulary."""
    _declared(declared)
    return shape()


# ── Step 1 · the inbox ───────────────────────────────────────────────────────────────────────────
#: The probe words the Integrations hub's own `_integration_probe` answers in. Spelled here only to
#: be READ — this flow never decides which of them a config table deserves.
PROBE_CONNECTED = "connected"
PROBE_ACTION_NEEDED = "action_needed"
PROBE_NOT_STARTED = "not_started"


def _mailbox_verdict(mailbox) -> dict:
    """`mailbox` is `{probe, host, account, enabled, last_status, last_ok}` — the hub's own probe
    plus the mailbox row's own account fields. The probe word is ASKED, never re-derived."""
    mb = mailbox or {}
    probe = _s(mb.get("probe")) or PROBE_NOT_STARTED
    detail = {"probe": probe, "account": _s(mb.get("account")),
              "host_is_set": bool(_s(mb.get("host"))), "enabled": bool(mb.get("enabled")),
              "last_status": _s(mb.get("last_status"))}
    if probe == PROBE_NOT_STARTED or not _s(mb.get("host")):
        return gw.verdict(detail=detail)
    reasons = []
    if probe == PROBE_ACTION_NEEDED or not mb.get("enabled"):
        reasons.append("The mailbox is saved but switched off, so nothing is being fetched — "
                       "turn it on, then use Test connection")
    # A FAILING MAILBOX IS NOT A FINISHED STEP, and its own words are repeated rather than
    # summarised: the sweep already writes a sentence a person can act on ("login rejected: …"),
    # and rewriting it here would be a second, vaguer answer to what went wrong.
    if _s(mb.get("last_status")) and mb.get("last_ok") is False:
        reasons.append("The last fetch did not succeed: %s" % _s(mb.get("last_status")))
    return gw.verdict(done=not reasons, started=True, needs_input=tuple(reasons), detail=detail)


# ── Step 2 · the source and its report ───────────────────────────────────────────────────────────
def _source_verdict(source, report_key) -> dict:
    src = source or {}
    want = _s(report_key)
    declared_reports = [_s(k) for k in (src.get("report_keys") or ()) if _s(k)]
    detail = {"source_id": _s(src.get("id")), "label": _s(src.get("label")),
              "processor": _s(src.get("processor")), "report_key": want,
              "declared_reports": declared_reports}
    if not _s(src.get("id")):
        return gw.verdict(detail=detail)
    reasons = []
    if not declared_reports:
        reasons.append("This source declares no reports yet, so a fetched file would have nothing "
                       "to land under")
    elif want and want not in declared_reports:
        reasons.append("This source does not declare a report called %r — it declares: %s"
                       % (want, ", ".join(declared_reports)))
    return gw.verdict(done=not reasons, started=True, needs_input=tuple(reasons), detail=detail)


# ── Step 3 · which attachment is this report ─────────────────────────────────────────────────────
def _rule_verdict(rules, report_key, *, example=None) -> dict:
    """`rules` is `[{pattern, upload_type, auto}]` as the mailbox row declares them, already widened
    by the caller with the patterns the platform derives for a registered report. `example` is a
    filename the caller has actually seen, matched through the SWEEPS' OWN matcher — so a rule this
    step calls ready is a rule that really routes, and no second glob interpreter exists."""
    want = _s(report_key)
    mine = [r for r in (rules or ()) if _s(r.get("upload_type")) == want]
    detail = {"report_key": want, "rules": [_s(r.get("pattern")) for r in mine],
              "rules_total": len([r for r in (rules or ()) if _s(r.get("pattern"))]),
              "auto": any(r.get("auto") for r in mine), "example": _s(example)}
    if not mine:
        return gw.verdict(needs_input=(
            "No filename rule routes an attachment to this report, so an email carrying it would "
            "be left in the inbox — add a rule such as *employee*kpi* pointing at this report",),
            detail=detail, started=bool(detail["rules_total"]))
    return gw.verdict(done=True, started=True, detail=detail)


# ── Step 4 · what this tenant wants measured ─────────────────────────────────────────────────────
def _categories_verdict(decl) -> dict:
    cats = decl["categories"]
    detail = {"count": len(cats),
              "categories": [{"key": _s(c.get("key")), "label": _s(c.get("label")),
                              "value_kind": _s(c.get("value_kind"))} for c in cats]}
    if not cats:
        # NOT a blocker phrased as an absence of data: the tenant has declared nothing, and the
        # reader downstream REFUSES the whole report in that state rather than landing figures
        # against another tenant's words. Say that, and say where it is done.
        return gw.verdict(needs_input=(
            "This company has not declared any measured categories yet. Until it does, a report "
            "line has nothing to map to and the whole report is refused — declare them first.",),
            detail=detail)
    return gw.verdict(done=True, started=True, detail=detail)


# ── Step 5 · the report's own columns ────────────────────────────────────────────────────────────
def _columns_verdict(calibration, decl, *, header=None, resolve=None, measure_for=None,
                     match=None) -> dict:
    """The mapping, judged by THE READER'S OWN RULES.

    `resolve`, `measure_for` and `match` are `pos_report_feed.resolve_metric_columns`,
    `_measure_for` and `match_metric` — passed in, so this module stays pure AND so a column this
    step calls ready is a column that reader will really land. Re-deriving "is this mapping usable"
    is how a wizard comes to show a green tick over a feed that lands nothing.
    """
    cal = dict(calibration or {})
    bindings = dict(cal.get("column_bindings") or {})
    declared_cols = list(cal.get("metric_columns") or ())
    missing_bindings = [label for field, label in REQUIRED_BINDINGS if not _s(bindings.get(field))]
    detail = {"bindings": {k: _s(v) for k, v in bindings.items()},
              "missing_bindings": missing_bindings,
              "declared_columns": len(declared_cols),
              "header_seen": bool(header),
              "columns": [], "problems": [], "unmapped": [], "measureless": []}
    reasons = []
    for field, label in REQUIRED_BINDINGS:
        if not _s(bindings.get(field)):
            reasons.append("Nothing says which column is %s, so a figure cannot reach %s"
                           % (label, "a day" if field == "business_date" else "a person"))
    if not declared_cols:
        reasons.append("No column on this report is declared as a measure yet, so nothing would be "
                       "read from it")
        return gw.verdict(started=bool(bindings), needs_input=tuple(reasons), detail=detail)

    # WITHOUT A SAMPLE HEADER the declaration can still be checked for the two things that are
    # facts about the DECLARATION itself — a missing measure, and a column mapped to no declared
    # category. Whether the column EXISTS on the file is a fact about the file, and absence of a
    # sample is reported as "not checked", never as agreement.
    if header:
        resolved, problems = resolve(list(header), declared_cols)
        detail["problems"] = [{"column": _s(p.get("column")), "why": _s(p.get("why"))}
                              for p in problems]
        for p in problems:
            reasons.append("Declared column %r cannot be used: %s"
                           % (_s(p.get("column")), _s(p.get("why"))))
    else:
        resolved = [{"column": _s(d.get("column") or d.get("header")),
                     "label": _s(d.get("label")) or _s(d.get("column") or d.get("header")),
                     "measure": _s(d.get("measure")), "index": None}
                    for d in declared_cols if isinstance(d, dict)] or \
                   [{"column": _s(d), "label": _s(d), "measure": "", "index": None}
                    for d in declared_cols]

    for spec in resolved:
        key, basis = match(spec.get("label"), catalog=list(decl["categories"]))
        measure, note = measure_for(spec, key, list(decl["categories"]))
        row = {"column": _s(spec.get("column")), "label": _s(spec.get("label")),
               "metric_key": _s(key), "basis": _s(basis), "measure": _s(measure),
               "note": _s(note)}
        detail["columns"].append(row)
        if not measure:
            detail["measureless"].append(row["column"])
        if not key:
            detail["unmapped"].append(row["column"])
    if detail["measureless"]:
        reasons.append("These columns do not say whether they hold money or a count, so nothing is "
                       "read from them: %s" % ", ".join(detail["measureless"]))
    if detail["unmapped"]:
        reasons.append("These columns are not mapped to a declared category, so their figures are "
                       "reported but not counted: %s" % ", ".join(detail["unmapped"]))
    started = bool(bindings or declared_cols)
    return gw.verdict(done=not reasons, started=started, needs_input=tuple(reasons), detail=detail)


# ── Step 6 · did it actually arrive ──────────────────────────────────────────────────────────────
def _arrival_verdict(arrival, *, today=None) -> dict:
    """`arrival` is `{rows, last_date, last_seen_days, last_run_status, last_run_ok}`.

    AN EMPTY LANDING IS NEVER A GREEN TICK, and a stale one is not either — which is the §19.19
    lesson in its own words: a sweep's status is not a reliable record of what it did, so what is
    judged here is the FIGURES, with the run's own status reported beside them.
    """
    ar = arrival or {}
    rows = int(ar.get("rows") or 0)
    days = ar.get("last_seen_days")
    detail = {"rows": rows, "last_date": _s(ar.get("last_date")),
              "last_seen_days": days, "fresh_within_days": FRESH_DAYS,
              "last_run_status": _s(ar.get("last_run_status"))}
    if not rows:
        reasons = ["No figure from this report has landed yet. Use Run now on the mailbox, or send "
                   "the file yourself on this report's row, and come back."]
        if _s(ar.get("last_run_status")) and ar.get("last_run_ok") is False:
            reasons.append("The last fetch said: %s" % _s(ar.get("last_run_status")))
        return gw.verdict(needs_input=tuple(reasons), detail=detail)
    if days is not None and int(days) > FRESH_DAYS:
        return gw.verdict(started=True, detail=detail, needs_input=(
            "Figures landed, but the most recent is %d days old (%s) — for a report emailed daily "
            "that means the feed has stopped." % (int(days), _s(ar.get("last_date"))),))
    return gw.verdict(done=True, started=True, detail=detail)


# ── Step 7 · what the daily numbers read ─────────────────────────────────────────────────────────
def _authority_verdict(decl, arrival) -> dict:
    """SKIPPED, not "needs input", when the tenant has not switched over and the figures are landing.

    A tenant may deliberately keep the reps' declarations as what pays and use the feed only to
    check them — that is what the pair exists for. A flow that called that an unfinished step would
    be pressing somebody to move money, which is not a wizard's business.
    """
    detail = {"metric_authority": decl["metric_authority"] or "declaration",
              "is_feed": decl["authority_is_feed"]}
    if decl["authority_is_feed"]:
        return gw.verdict(done=True, started=True, detail=detail)
    if int((arrival or {}).get("rows") or 0) > 0:
        return gw.verdict(skipped=True, started=True, detail=detail)
    return gw.verdict(detail=detail)


# ── The whole flow ───────────────────────────────────────────────────────────────────────────────
def verdicts(declared, facts, *, resolve=None, measure_for=None, match=None) -> dict:
    """One verdict per step, from facts the caller has already read.

    The three callables are the READER's own rules (see `_columns_verdict`). They are required: a
    default that re-implemented them here would be a second answer to "is this mapping usable".
    """
    if not (callable(resolve) and callable(measure_for) and callable(match)):
        raise ValueError("verdicts() needs the reader's own resolve / measure_for / match — a "
                         "second copy of those rules is what makes a wizard lie about a feed")
    decl = _declared(declared)
    f = facts or {}
    arrival = f.get("arrival") or {}
    return {
        STEP_MAILBOX: _mailbox_verdict(f.get("mailbox")),
        STEP_SOURCE: _source_verdict(f.get("source"), f.get("report_key")),
        STEP_RULE: _rule_verdict(f.get("rules"), f.get("report_key"), example=f.get("example_file")),
        STEP_CATEGORIES: _categories_verdict(decl),
        STEP_COLUMNS: _columns_verdict(f.get("calibration"), decl, header=f.get("header"),
                                       resolve=resolve, measure_for=measure_for, match=match),
        STEP_ARRIVAL: _arrival_verdict(arrival),
        STEP_AUTHORITY: _authority_verdict(decl, arrival),
    }


def describe(declared, facts, *, resolve=None, measure_for=None, match=None) -> dict:
    """One report's whole setup: status, where to pick up, progress and the rail."""
    flow_steps = steps(declared)
    out = gw.describe(flow_steps, verdicts(declared, facts, resolve=resolve,
                                           measure_for=measure_for, match=match))
    f = facts or {}
    src = f.get("source") or {}
    out["source_id"] = _s(src.get("id"))
    out["source_label"] = _s(src.get("label"))
    out["report_key"] = _s(f.get("report_key"))
    out["report_label"] = _s(f.get("report_label")) or _s(f.get("report_key"))
    return out


def summarize(describes) -> dict:
    """The board: how many reports at each status, and which step they are getting stuck at."""
    return gw.summarize(describes)
