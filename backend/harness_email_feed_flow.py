"""Proof harness: getting a report emailed in, as a flow somebody can leave halfway (§COMMCALC-07.8).

WHY THIS EXISTS. The owner, 2026-12-03: *"give me the steps how i can do this myself in metrics pro …
then make these steps as a work flow in metrics pro in the integrations and uploads … since there
are a lot of confusion in that module"*. The confusion is structural: the six facts a report needs
before it is measured are each owned by a different screen, and NOTHING anywhere says how far a
given report got. This flow is the missing answer, and its subject is ONE REPORT.

WHAT IS PROVED HERE:
  A  the shape: seven steps, declared once, in an order the work can be done in, and `shape()` takes
     no arguments so a tenant that declared nothing still gets a rail
  B  the tenant's own categories are a REQUIRED argument — no house default, no silent fall back
  C  the reader's own rules are REQUIRED callables — this module may not re-derive "is this usable"
  D  each step's verdict, walked from nothing to finished
  E  the two states a green tick must never hide: no figures, and stale figures
  F  the optional step is SKIPPED, never "needs input", once the figures are landing
  G  the whole flow against the REAL reader (`pos_report_feed`) and a REAL wide header
  H  one home: no second status vocabulary, no second glob matcher, no second measure rule
  Z  negative controls: each check planted with its own defect must fail

No DB, no network, no framework. Run:  cd backend && python3 harness_email_feed_flow.py
"""
import os
import re
import sys

sys.path.insert(0, ".")

from app.modules.commcalc import email_feed_flow as ff      # noqa: E402
from app.modules.commcalc import pos_report_feed as feed     # noqa: E402
from app.modules.core import guided_workflow as gw           # noqa: E402
from app.modules.core import workflow_index as wi            # noqa: E402

PASS = FAIL = 0
_HERE = os.path.dirname(os.path.abspath(__file__))

READER = {"resolve": feed.resolve_metric_columns, "measure_for": feed._measure_for,
          "match": feed.match_metric}


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ %s" % msg)
    else:
        FAIL += 1
        print("  ✗ %s" % msg)


def eq(got, want, msg):
    ok(got == want, msg if got == want else "%s (got %r, want %r)" % (msg, got, want))


def read(path):
    return open(os.path.join(_HERE, path), encoding="utf-8").read()


def status(v):
    return gw.status_of(v)


# ── the fixtures. The column names are THIS HARNESS's invention: a tenant's real words living in a
# harness is the hard-coding RULE TWO forbids, and this file proves a MECHANISM. ─────────────────
CATS = [{"key": "margin", "label": "Margin", "value_kind": "amount"},
        {"key": "parcels", "label": "Parcels", "value_kind": "count"}]
DECLARED = {"categories": CATS, "metric_authority": "declaration"}
DECLARED_FEED = {"categories": CATS, "metric_authority": "feed"}
HEADER = ["Worker", "Day", "Margin", "Parcels"]
CAL = {"column_bindings": {"employee": "Worker", "business_date": "Day"},
       "metric_columns": [{"column": "Margin", "measure": "amount"},
                          {"column": "Parcels", "measure": "units"}]}

NOTHING = {"report_key": "worker_kpi"}
WIRED = {
    "report_key": "worker_kpi", "report_label": "Employee KPI",
    "mailbox": {"probe": "connected", "host": "imap.example.test", "account": "ops@example.test",
                "enabled": True, "last_status": "3 attachments", "last_ok": True},
    "source": {"id": "SRC", "label": "Back office", "processor": "pos_report",
               "report_keys": ["worker_kpi"]},
    "rules": [{"pattern": "*employee*kpi*", "upload_type": "worker_kpi", "auto": True}],
    "calibration": CAL, "header": HEADER,
    "arrival": {"rows": 42, "last_date": "2026-12-02", "last_seen_days": 1,
                "last_run_status": "ok", "last_run_ok": True},
}


def describe(declared=DECLARED, facts=WIRED):
    return ff.describe(declared, facts, **READER)


print("\nA. the shape: seven steps, declared once, in an order the work can be done in")
shape = ff.shape()
eq([s["key"] for s in shape], list(ff.STEP_ORDER), "the steps are in the declared order")
eq(len(shape), 7, "seven steps")
ok(all(s["screen"] for s in shape), "every step names the screen the work is really done on")
ok(ff.shape.__code__.co_argcount == 0,
   "shape() takes no arguments, so core/workflow_index can read it without a tenant's declarations")
eq(wi.locate("email_feed_setup", "columns")["position"], 5,
   "the index places the flow's fifth step fifth, and so gives it Back and Next")
eq(wi.locate("email_feed_setup", "mailbox")["back"]["is_board"], True,
   "the first step's Back is the board, because a flow has to begin somewhere")
ok(not shape[-1]["required"], "the last step is optional, on purpose — it decides what PAYS")
ok(len({s["key"] for s in shape}) == 7, "no step key is used twice")

print("\nB. the tenant's own categories are a REQUIRED argument (owner 2026-10-30)")
for bad, why in ((None, "nothing at all"), ({}, "an empty dict"),
                 ({"metric_authority": "feed"}, "declarations that omit categories")):
    try:
        ff.steps(bad)
        ok(False, "%s must be refused" % why)
    except ValueError as e:
        ok("categories" in str(e), "%s is refused, naming what is missing" % why)
no_cats = ff.verdicts({"categories": []}, WIRED, **READER)
eq(status(no_cats["categories"]), "needs_input",
   "a tenant that has declared NO categories is told so, never measured against other words")
ok("declared any measured categories" in " ".join(no_cats["categories"]["needs_input"]),
   "…in a sentence that says what to do, and nothing is silently defaulted")

print("\nC. the reader's own rules are REQUIRED — no second copy of 'is this mapping usable'")
for kw in ("resolve", "measure_for", "match"):
    args = dict(READER)
    args[kw] = None
    try:
        ff.verdicts(DECLARED, WIRED, **args)
        ok(False, "a missing %s must be refused" % kw)
    except ValueError as e:
        ok("second copy" in str(e), "a missing %s is refused, with the reason" % kw)

print("\nD. each step's verdict, walked from nothing to finished")
empty = ff.verdicts(DECLARED, NOTHING, **READER)
eq([status(empty[k]) for k in ff.STEP_ORDER],
   ["not_started", "not_started", "needs_input", "done", "needs_input", "needs_input",
    "not_started"],
   "with nothing set up, only the already-declared categories are done")
full = ff.verdicts(DECLARED_FEED, WIRED, **READER)
eq([status(full[k]) for k in ff.STEP_ORDER], ["done"] * 7, "fully wired, every step is done")
d = describe(DECLARED_FEED)
eq(d["progress"]["done"], 7, "the progress count is the shared home's, not this module's")
ok(d["resume"] is None, "a finished flow has nothing to resume")
eq(describe(DECLARED, NOTHING)["resume"], "mailbox",
   "an untouched flow resumes at the first step, not at the first FAILING one")
# the mailbox's own words are repeated, never summarised into something vaguer
off = ff.verdicts(DECLARED, dict(WIRED, mailbox=dict(WIRED["mailbox"], enabled=False)), **READER)
eq(status(off["mailbox"]), "needs_input", "a saved-but-switched-off mailbox is not a finished step")
failing = ff.verdicts(DECLARED, dict(WIRED, mailbox=dict(
    WIRED["mailbox"], last_ok=False, last_status="login rejected: app password required")), **READER)
ok("app password required" in " ".join(failing["mailbox"]["needs_input"]),
   "a failing fetch repeats the sweep's OWN sentence rather than rewriting it")
wrong_report = ff.verdicts(DECLARED, dict(WIRED, source=dict(
    WIRED["source"], report_keys=["other_report"])), **READER)
eq(status(wrong_report["source"]), "needs_input",
   "a source that does not declare THIS report is not a finished step")
ok("other_report" in " ".join(wrong_report["source"]["needs_input"]),
   "…and it says what the source does declare, so the mismatch is visible")
norule = ff.verdicts(DECLARED, dict(WIRED, rules=[]), **READER)
eq(status(norule["rule"]), "needs_input", "no filename rule means the attachment is never routed")

print("\nE. the two states a green tick must never hide")
none_landed = ff.verdicts(DECLARED, dict(WIRED, arrival={"rows": 0}), **READER)
eq(status(none_landed["arrival"]), "needs_input", "no figures landed is NOT done")
stale = ff.verdicts(DECLARED, dict(WIRED, arrival={
    "rows": 900, "last_date": "2026-11-10", "last_seen_days": 23}), **READER)
eq(status(stale["arrival"]), "needs_input", "figures that stopped arriving are NOT done either")
ok("23 days old" in " ".join(stale["arrival"]["needs_input"]),
   "…and the sentence says how old, because 'stale' alone is not actionable")
eq(stale["arrival"]["detail"]["fresh_within_days"], ff.FRESH_DAYS,
   "the freshness window is declared once and reported, not hidden in a comparison")
with_error = ff.verdicts(DECLARED, dict(WIRED, arrival={
    "rows": 0, "last_run_status": "no attachment matched", "last_run_ok": False}), **READER)
ok("no attachment matched" in " ".join(with_error["arrival"]["needs_input"]),
   "an empty landing reports the run's own reason beside it")

print("\nF. the optional step is SKIPPED, never 'needs input', once figures are landing")
eq(status(full["authority"]), "done", "a tenant that switched the authority to the feed is done")
on_decl = ff.verdicts(DECLARED, WIRED, **READER)
eq(status(on_decl["authority"]), "skipped",
   "a tenant keeping its reps' declarations as what pays is SKIPPED, not nagged")
eq(status(empty["authority"]), "not_started", "…and before anything lands it is simply not started")
ok(gw.is_finished(ff.steps(DECLARED), on_decl),
   "a flow whose only open step is the skipped optional one IS finished")

print("\nG. the column step is judged by the REAL reader, against a real wide header")
cols = ff.verdicts(DECLARED, WIRED, **READER)["columns"]
eq(status(cols), "done", "a mapping the reader can honour reads as done")
eq(sorted(c["metric_key"] for c in cols["detail"]["columns"]), ["margin", "parcels"],
   "each declared column is matched to a declared category by the reader's OWN ladder")
missing_day = ff.verdicts(DECLARED, dict(WIRED, calibration=dict(
    CAL, column_bindings={"employee": "Worker"})), **READER)["columns"]
eq(status(missing_day), "needs_input", "a mapping with no day column cannot reach a day")
ok("the day" in " ".join(missing_day["needs_input"]), "…and the sentence names the day")
no_measure = ff.verdicts(DECLARED, dict(WIRED, calibration=dict(
    CAL, metric_columns=[{"column": "Margin"}])), **READER)["columns"]
eq(status(no_measure), "needs_input", "a column that does not say money-or-count is not ready")
ok("money or a count" in " ".join(no_measure["needs_input"]),
   "…in the words a person can act on, from the same rule the reader applies")
absent = ff.verdicts(DECLARED, dict(WIRED, calibration=dict(
    CAL, metric_columns=[{"column": "Nowhere", "measure": "amount"}])), **READER)["columns"]
eq(status(absent), "needs_input", "a declared column the FILE does not carry is refused")
ok(any("Nowhere" in p["column"] for p in absent["detail"]["problems"]),
   "…and the reader's own problem is carried through, not restated")
nosample = ff.verdicts(DECLARED, dict(WIRED, header=None), **READER)["columns"]
eq(nosample["detail"]["header_seen"], False,
   "with no sample file, that is REPORTED rather than treated as agreement")
eq(status(nosample), "done",
   "…and the declaration's own facts are still checked, so the step is not stuck on a sample")
unmapped = ff.verdicts(DECLARED, dict(
    WIRED, header=HEADER + ["Mystery"],
    calibration=dict(CAL, metric_columns=list(CAL["metric_columns"]) +
                     [{"column": "Mystery", "measure": "amount"}])), **READER)["columns"]
eq(status(unmapped), "needs_input", "a column matching no declared category is not silently dropped")
ok("not counted" in " ".join(unmapped["needs_input"]),
   "…and the sentence says what happens to its figures")

print("\nH. one home — no second vocabulary, no second matcher, no second measure rule")
src = read("app/modules/commcalc/email_feed_flow.py")
code = re.sub(r'"""[\s\S]*?"""', "", src)
ok("guided_workflow as gw" in src, "the rail and the statuses are the shared home's")
ok("def status_of" not in code and "def rail" not in code and "def progress" not in code,
   "…and this module carries no copy of them")
ok("def resolve_metric_columns" not in code and "def _measure_for" not in code
   and "def match_metric" not in code,
   "the reader's rules are PASSED IN, never re-implemented here")
ok("fnmatch" not in code and "glob" not in code,
   "no second glob interpreter: the sweeps' own matcher answers which rule routes a file")
_imports = [ln.strip() for ln in code.splitlines()
            if ln.startswith("import ") or ln.startswith("from ")]
eq(_imports, ["from __future__ import annotations",
              "from app.modules.core import guided_workflow as gw"],
   "PURE: the only import is the shared flow home — no client, no framework, no I/O")
ok("email_feed_setup" in read("app/modules/core/workflow_index.py"),
   "the flow is a ROW in the one workflow index, so Back and Next come for free")
ok("COMMCALC-07.8" in read("app/modules/core/workflow_index.py"),
   "…carrying its index section, so the map says where this is documented")

print("\nZ. negative controls — a check that cannot fail is not a check")
ok(status(gw.verdict(done=True)) == "done", "control: the shared status vocabulary answers at all")
ok(ff._s(None) == "" and ff._s("  x ") == "x", "control: the trim helper really trims")
planted = dict(WIRED, arrival={"rows": 42, "last_date": "2026-12-02",
                               "last_seen_days": ff.FRESH_DAYS + 1})
ok(status(ff.verdicts(DECLARED, planted, **READER)["arrival"]) == "needs_input",
   "control: one day past the window flips the arrival verdict, so the window is really applied")
ok(status(ff.verdicts(DECLARED, dict(WIRED, arrival={
    "rows": 42, "last_date": "2026-12-02", "last_seen_days": ff.FRESH_DAYS}),
    **READER)["arrival"]) == "done",
   "control: exactly at the window it is still fresh — the boundary is inclusive and pinned")

print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
