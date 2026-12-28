"""AN ARRIVAL IS NOT AN IMPORT UNTIL SOMETHING READS IT — the one home (index §COMMCALC-107). PURE.

The owner, 2026-12-07: *"kpi reports are ingested in emails , how to see them in the portal , create a
proper workflow ot see the new reports ingested and make them useful"*.

MEASURED FIRST, in production, before a line was written. Four tenants have an inbox sweep switched
on and three were landing files that morning. The KPI one — Vzone's `*Employee*Analysis*` rule —
journalled `ok · 16 rows` at 7:07 AM ET and had done so every day since 3 December. The rows were
there. They were captured as TEXT in `raw_custom_import` under the report key `kpi_details`, bound
to no dataset, so **not one report, dashboard or scorecard reads one of them**. Every surface in the
platform said that feed was healthy, because every surface answers *"did it arrive"*:
`/admin/import-health` (freshness per expected feed), the per-mailbox import history, the sweep's
own status line. **Nothing answered "can anybody see it".**

THE CLASS, NOT THE INSTANCE. The instance is "the Vzone KPI report is invisible". The class is
**a journal row is not an answer to "is this report usable"** — the same shape as §19.19 (a sweep's
status is not a reliable record of what it did), one step further along the pipe. So this module
answers the question that had no home, for every door and every tenant, and it answers it from facts
their owners already hold:

    what a journal row says happened   `classify` / `row_state` / `tally`  (THIS module, see below)
    will any report read this table    `data_lineage_registry.reader_reach`      — passed IN
    where those figures are visible    `data_lineage_registry.reader_surface`    — passed IN
    did THIS org bind this sheet       `router._custom_report_binding`           — passed IN

WHY THE CLASSIFICATION MOVED HERE. "What does this journal row say happened" had exactly one copy,
an if/elif ladder inside the per-mailbox health endpoint, and that ladder had no branch for two of
the statuses the journal writes (`superseded`, `duplicate`) — a run whose every attachment was
superseded tallied as nothing at all. A second copy in a new board would have made it two copies
that disagree, which this house calls the duplicate defect. One home, and an unclassified status is
reported as `unknown` rather than dropped.

EVERY INPUT IS A REQUIRED ARGUMENT, AND TWO OF THEM REFUSE (owner 2026-10-30 + 2026-09-20).
`destination` cannot be reached without the registry's own `reach` verdict, and cannot be reached
without this ORGANISATION's answer to "is this sheet bound to a dataset" (`capture_only`). A caller
that has not asked the registry or has not asked the org would otherwise answer the one way that
hid the defect — "a report reads this" — while looking fine. Nothing here defaults to another
report's surface or another tenant's words, and a landing whose readers were never measured says
exactly that instead of claiming either answer.

NO I/O, NO ORG, NO VENDOR AND NO TENANT NAME (RULE TWO). It cannot tell you a carrier, a mailbox or
a report; those are rows in a tenant's database and arrive as arguments.

Proof: `backend/harness_report_arrivals.py` (DB-free) ·
`backend/tests/unit/test_an_arrival_that_reaches_no_report_says_so.py` ·
`backend/tests/integration/test_report_arrivals_endpoint.py`.
"""

from urllib.parse import quote as _quote

# ══════════════════════════════════════════════════════════════════════════════════════════════════
# WHAT A JOURNAL ROW SAYS HAPPENED — one home, dereferenced by every surface that tallies arrivals
# ══════════════════════════════════════════════════════════════════════════════════════════════════
OK = "ok"                      # landed clean, nothing else to say
PARTIAL = "partial"            # landed, and the lander had something to report about it
REFUSED = "refused"            # a guard refused the file (price guard, shrink guard, …)
PARSE_SKIP = "parse_skip"      # read fine, produced no usable row ("parsed 0 …")
ERROR = "error"                # the ingest failed
SUPERSEDED = "superseded"      # a newer copy of the same report in the same mailbox won
DUPLICATE = "duplicate"        # the same attachment had already been ingested
UNKNOWN = "unknown"            # a status nobody has classified — VISIBLE, never dropped

#: Every state, in the order a person reads them (worst last is deliberate: the eye lands on it).
STATES = (OK, PARTIAL, SUPERSEDED, DUPLICATE, PARSE_SKIP, REFUSED, ERROR, UNKNOWN)

LABELS = {
    OK: "ingested clean",
    PARTIAL: "ingested with a caveat",
    SUPERSEDED: "superseded by a newer copy",
    DUPLICATE: "already imported",
    PARSE_SKIP: "read, but produced no rows",
    REFUSED: "refused by a guard",
    ERROR: "errored",
    UNKNOWN: "not classified",
}

#: THE MARKER the 0-row parse writes into its own detail, and that this classification reads back
#: out of it. Spelled ONCE, here, and dereferenced by the lander that writes it: the writer and the
#: reader of one sentence have to agree, and two literals eventually do not.
PARSE_SKIP_MARKER = "parsed 0"


def _s(v) -> str:
    return str(v or "").strip()


def row_detail(row) -> str:
    """What this journal row says, whichever journal wrote it.

    `commcalc.email_processed` says `detail`; `commcalc.upload_trace` (mig 202, the universal ingest
    trace) says `error` for a failure and `note` for a caveat. One reader for all three, so a trace
    row that errored is never classified as a clean arrival for want of a column name.
    """
    r = row or {}
    return _s(r.get("detail")) or _s(r.get("error")) or _s(r.get("note"))


def _duplicate_marker() -> str:
    """The named marker a refused duplicate carries, from the module that WRITES it.

    Imported lazily so this module stays importable with no database layer behind it: the import
    resolves one string and touches nothing. If that module ever moves, the duplicate branch below
    degrades to the generic `refused`, which is wrong-but-visible rather than silently green — and
    `harness_report_arrivals` §A fails the build on it.
    """
    try:
        from app.core.import_batches import DUPLICATE_MARKER
        return DUPLICATE_MARKER
    except Exception:
        return ""


def classify(status, detail="", marker="") -> str:
    """One of `STATES`, for any status any lander writes. Never raises.

    The three branches that existed before this module (`ok`→ok/partial, `skipped`→parse_skip/refused,
    `error`→error) keep their EXACT behaviour, because a surface that has reported those words for
    months must not start reporting different ones.

    THE TWO JOURNALS DO NOT SPEAK THE SAME WORDS, which the first live run of the arrivals board
    found and no fixture had: `email_processed` writes `ok|error|skipped|superseded|duplicate`, while
    `upload_trace` writes `ok|partial|skipped|error` — and carries the lander's own NAMED reason in
    its `skipped` column. So `partial` is a status here too (56 rows of it in a fortnight, every one
    of which would otherwise have read `unknown`), and a duplicate is recognised by that MARKER
    rather than by its sentence, because matching prose is how a reader starts disagreeing with the
    writer. Anything still unclassified is `unknown` — visible, never silence.
    """
    st = _s(status).lower()
    det = _s(detail)
    mk = _s(marker).lower()
    if st == OK:
        return PARTIAL if det else OK
    if st == PARTIAL:
        return PARTIAL
    if st == "skipped":
        dup = _duplicate_marker()
        if dup and mk == dup.lower():
            return DUPLICATE
        return PARSE_SKIP if PARSE_SKIP_MARKER in det.lower() else REFUSED
    if st == ERROR:
        return ERROR
    if st == SUPERSEDED:
        return SUPERSEDED
    if st == DUPLICATE:
        return DUPLICATE
    return UNKNOWN


def row_state(row) -> str:
    """`classify` applied to a journal row of either journal, markers and all."""
    r = row or {}
    return classify(r.get("status"), row_detail(r), r.get("skipped"))


def tally(rows) -> dict:
    """`{state: count}` over journal rows, with EVERY state present.

    A tally that omits the states at zero hides them: the reader cannot tell "no errors" from "this
    tally has no branch for errors", which is the defect the ladder this replaces actually had.
    """
    counts = {s: 0 for s in STATES}
    for r in rows or ():
        counts[row_state(r)] += 1
    return counts


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# WHERE THE FIGURES CAN BE SEEN — the question that had no home
# ══════════════════════════════════════════════════════════════════════════════════════════════════
DEST_REPORT = "report"              # a report reads this landing, and here is where to look
DEST_CAPTURED_ONLY = "captured_only"  # the rows are captured as text and nothing reads them yet
DEST_NO_READER = "no_reader"        # measured: nothing reads this landing
DEST_UNMEASURED = "unmeasured"      # the readers were never measured — claim nothing

DEST_LABELS = {
    DEST_REPORT: "readable in a report",
    # NOT "no report reads it" (§COMMCALC-143): that is a universal negative the board cannot see
    # far enough to make. What it knows is that nothing is DECLARED to read the sheet under this key.
    DEST_CAPTURED_ONLY: "captured — no declared reader",
    DEST_NO_READER: "no report reads this landing",
    DEST_UNMEASURED: "not measured",
}

#: The screen that already shows a captured sheet's rows back to a person (the custom-capture
#: viewer on Email Imports). It is where the figures ARE visible today, so a captured-only arrival
#: still gets a link — the state says the rows reach no report, the link says you can still read them.
CAPTURE_VIEWER = "/commcalc/email-imports"

#: The reach verdicts this module understands, spelled to match `data_lineage_registry`'s own
#: constants. They are COMPARED here, never re-derived: the verdict is the registry's.
_REACH_READ = "read"
_REACH_NO_READER = "no_reader"


def destination(*, table, report_key, reach, surface, capture_only, capture_readers) -> dict:
    """"Where can a person SEE what this arrival landed?" → `{state, label, href, href_label, advice}`.

    REQUIRED, every one of them, and two of them refuse rather than default:

      `reach`        the `(verdict, sentence)` pair from `data_lineage_registry.reader_reach(table)`.
                     `None` raises: a caller that has not asked the registry would otherwise answer
                     "a report reads this", which is the answer that hid the defect.
      `capture_only` THIS ORGANISATION's answer to "the sheet is captured and bound to no dataset".
                     `None` raises, for the same reason and because it is a per-org declaration
                     (owner 2026-10-30: a tenant's own declaration is never defaulted).
      `capture_readers`
                     the reports that read this captured SHEET out of the capture, from
                     `capture_readers.capture_reading_reports(report_key, registry=…)`. `None`
                     raises: before §COMMCALC-143 this module answered "no report reads it" of a
                     sheet it had never asked about, and the Activations report had been reading
                     that sheet all along. An empty tuple is a legitimate answer and means nobody
                     reads it — never a reason to borrow another sheet's reader.
      `surface`      the `(href, label)` pair for where those figures are displayed, measured in the
                     registry. `("", "")` is a legitimate answer and is reported as no link — never
                     another report's link.
    """
    if reach is None:
        raise ValueError(
            "destination() needs the lineage registry's own reach verdict for %r — pass "
            "data_lineage_registry.reader_reach(table); this module must not re-derive it"
            % (_s(table) or "<no table>",))
    if capture_only is None:
        raise ValueError(
            "destination() needs this organisation's own answer to 'is this sheet bound to a "
            "dataset' for %r — ask the org's binding; there is no house default for a tenant's "
            "own declaration" % (_s(report_key) or "<no report>",))
    if capture_readers is None:
        raise ValueError(
            "destination() needs the declared readers of the captured sheet %r — pass "
            "capture_readers.capture_reading_reports(report_key, registry=…); a sheet bound to no "
            "dataset may still be READ out of the capture, and this module must not decide that it "
            "is not" % (_s(report_key) or "<no report>",))

    verdict = _s((tuple(reach) + ("", ""))[0]).lower()
    sentence = _s((tuple(reach) + ("", ""))[1])
    href, href_label = (_s(x) for x in (tuple(surface or ("", "")) + ("", ""))[:2])
    key = _s(report_key)

    if capture_only and tuple(capture_readers):
        # BOUND TO NO DATASET, AND READ ANYWAY (§COMMCALC-143). The sheet's own reader resolves it
        # out of the capture, so the figures already reach a report and there is no setup to do.
        # The link is that reader's own, taken from the one home — never another sheet's.
        first = tuple(capture_readers)[0] or {}
        return {
            "state": DEST_REPORT,
            "label": DEST_LABELS[DEST_REPORT],
            "href": _s(first.get("href")),
            "href_label": _s(first.get("href_label")) or ("Open the report" if _s(first.get("href")) else ""),
            "advice": "",
        }

    if capture_only:
        return {
            "state": DEST_CAPTURED_ONLY,
            "label": DEST_LABELS[DEST_CAPTURED_ONLY],
            # The key is a tenant's own word, so it is URL-ENCODED into the query string rather
            # than pasted in: a `&` or `#` in a declared report key would otherwise mangle the link.
            "href": CAPTURE_VIEWER + ("?report=%s" % _quote(key, safe="") if key else ""),
            "href_label": "See the captured rows",
            # THE BASIS, NOT A UNIVERSAL NEGATIVE (§COMMCALC-143). A capture report resolves its
            # sheet by the COLUMNS it carries, not by the key it was filed under, so the board
            # cannot see every way these rows might be read — and the day it claimed it could, it
            # sent a person to map a sheet the Activations report had already read.
            "advice": ("These rows are captured as text under %s. No dataset is bound to it and no "
                       "report is declared to read that key, so map this sheet's columns to a "
                       "dataset to be sure the figures reach a report. A capture report may still "
                       "pick the sheet up by its columns — Email Imports shows the rows that "
                       "arrived." % (key or "this report")),
        }
    if verdict == _REACH_READ:
        return {"state": DEST_REPORT, "label": DEST_LABELS[DEST_REPORT],
                "href": href, "href_label": href_label or ("Open the report" if href else ""),
                "advice": ""}
    if verdict == _REACH_NO_READER:
        # The sentence is the REGISTRY'S. Re-wording it here would be the second copy of the one
        # piece of advice that tells somebody which file to upload instead.
        return {"state": DEST_NO_READER, "label": DEST_LABELS[DEST_NO_READER],
                "href": "", "href_label": "", "advice": sentence}
    return {"state": DEST_UNMEASURED, "label": DEST_LABELS[DEST_UNMEASURED],
            "href": "", "href_label": "", "advice": ""}
