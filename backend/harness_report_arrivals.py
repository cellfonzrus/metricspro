"""BUILD GATE + DB-FREE PROOF — an arrival is not an import until something reads it (§COMMCALC-107).

No database, no network: the real modules, exercised directly.

WHAT IT PROVES
  A. the two verdicts are the ones the surface shows — every journal status classifies, the states
     are labelled, and the tally names every state even at zero
  B. the REFUSALS hold: `destination` cannot be reached without the registry's own reach verdict or
     without this organisation's own binding answer
  C. nothing borrows another report's surface or another tenant's words
  D. ONE HOME, LOCKED: the classification ladder is gone from the router and the router dereferences
     this module instead, so the two surfaces cannot drift apart again
  E. the lineage registry's "where is this shown" stays a DEREFERENCE, never a second map in the API
  F. the board is GATED, and declared on the import-channel surface so the lock sweeps it

WHY D AND F ARE LOCKS AND NOT TESTS. Both failure modes are silent. A ladder re-grown in the router
would pass every test in the suite while answering a different question from this module; a gate
taken off the board would pass every test too, because no test can notice a right nobody checks.
Those are the two ways this fix un-wires, so they fail the BUILD (CLAUDE.md, 2026-09-20).

Run:  cd backend && python3 harness_report_arrivals.py
"""
import os
import re
import sys

sys.path.insert(0, ".")

from app.modules.commcalc import data_lineage_registry as LIN   # noqa: E402
from app.modules.commcalc import report_arrival as RA            # noqa: E402

PASS, FAIL = 0, 0
ROOT = ".."


def ok(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def strip_comments(src):
    """Python comments out, strings kept. A lock that reads prose can be satisfied BY prose, and a
    `#` inside a string is data — the house has paid for both halves of this lesson."""
    out, i, n, quote = [], 0, len(src), None
    while i < n:
        c = src[i]
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(src[i + 1]); i += 2; continue
            if src.startswith(quote, i):
                i += len(quote); quote = None
                continue
            i += 1
            continue
        if src.startswith(('"""', "'''"), i):
            quote = src[i:i + 3]; out.append(quote); i += 3; continue
        if c in "'\"":
            quote = c; out.append(c); i += 1; continue
        if c == "#":
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        out.append(c); i += 1
    return "".join(out)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== A. what a journal row says happened ==")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
CASES = {
    ("ok", ""): RA.OK,
    ("ok", "saved 4 of 9"): RA.PARTIAL,
    ("skipped", "price guard refused it"): RA.REFUSED,
    ("skipped", "parsed 0 stores"): RA.PARSE_SKIP,
    ("error", "400: unreadable"): RA.ERROR,
    ("superseded", "a newer copy won"): RA.SUPERSEDED,
    ("duplicate", ""): RA.DUPLICATE,
    ("", ""): RA.UNKNOWN,
    ("something-new", ""): RA.UNKNOWN,
}
for (st, det), want in CASES.items():
    ok(f"A1 {st or '<blank>'}/{det or '<no detail>'} → {want}", RA.classify(st, det) == want,
       f"got {RA.classify(st, det)}")
ok("A2 every state is labelled", all(RA.LABELS.get(s) for s in RA.STATES))
ok("A3 LABELS declares nothing the states do not", set(RA.LABELS) == set(RA.STATES))
_tally = RA.tally([{"status": "ok"}, {"status": "superseded"}])
ok("A4 the tally names every state, including the ones at zero", set(_tally) == set(RA.STATES))
ok("A5 and counts the two the old ladder dropped",
   _tally[RA.SUPERSEDED] == 1 and _tally[RA.OK] == 1, _tally)
ok("A6 a trace row's `error` is read as its detail",
   RA.row_state({"status": "ok", "error": "something"}) == RA.PARTIAL)
ok("A7 a trace row's `note` is read as its detail",
   RA.row_state({"status": "ok", "note": "saved 4 of 9"}) == RA.PARTIAL)
ok("A8 classify never raises, whatever it is handed",
   RA.classify(None, None) == RA.UNKNOWN and RA.row_state(None) == RA.UNKNOWN)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== B. the refusals — a caller that has not asked cannot reach a verdict ==")
# ══════════════════════════════════════════════════════════════════════════════════════════════════


def refuses(**kw):
    try:
        RA.destination(**kw)
        return False
    except ValueError:
        return True


ok("B1 no verdict without the registry's reach",
   refuses(table="daily_sales_feed", report_key="x", reach=None, surface=("", ""),
           capture_only=False))
ok("B2 no verdict without this org's own binding answer",
   refuses(table="raw_custom_import", report_key="x", reach=("undeclared", ""), surface=("", ""),
           capture_only=None))
def _why(**kw):
    try:
        RA.destination(**kw)
    except ValueError as e:
        return str(e)
    return ""


ok("B3 the reach refusal names the function to call",
   "reader_reach" in _why(table="daily_sales_feed", report_key="x", reach=None,
                          surface=("", ""), capture_only=False))
ok("B4 the binding refusal names the report it was asked about",
   "kpi_details" in _why(table="raw_custom_import", report_key="kpi_details",
                         reach=("undeclared", ""), surface=("", ""), capture_only=None))


def _dest(**kw):
    base = {"table": "", "report_key": "", "reach": ("undeclared", ""), "surface": ("", ""),
            "capture_only": False}
    base.update(kw)
    return RA.destination(**base)


ok("B5 every argument is keyword-only, so no caller can pass them in the wrong order",
   RA.destination.__code__.co_argcount == 0)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== C. the verdicts, and what they never claim ==")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
read_dest = _dest(table="daily_sales_feed", report_key="daily_sales", reach=("read", ""),
                  surface=("/commcalc/sales-report", "Sales report"))
ok("C1 a landing a report reads points at that report",
   read_dest["state"] == RA.DEST_REPORT and read_dest["href"] == "/commcalc/sales-report")
cap = _dest(table="raw_custom_import", report_key="kpi_details", capture_only=True)
ok("C2 a captured sheet bound to nothing is NOT called readable",
   cap["state"] == RA.DEST_CAPTURED_ONLY)
ok("C3 and it says what to do about it, naming the report",
   "map" in cap["advice"].lower() and "kpi_details" in cap["advice"])
ok("C4 and it still links to where the rows can be seen",
   cap["href"].startswith(RA.CAPTURE_VIEWER))
nor = _dest(table="raw_sales_invoice", report_key="sales_by_invoice",
            reach=("no_reader", "No report reads this table yet."))
ok("C5 a measured-unread landing carries the REGISTRY's own sentence",
   nor["state"] == RA.DEST_NO_READER and nor["advice"] == "No report reads this table yet.")
und = _dest(table="raw_whatever", report_key="whatever")
ok("C6 an unmeasured landing claims nothing at all",
   und["state"] == RA.DEST_UNMEASURED and und["href"] == "" and und["advice"] == "")
ok("C7 a landing read somewhere with no measured surface offers no invented link",
   _dest(table="raw_mi", report_key="mi_report", reach=("read", ""))["href"] == "")
ok("C8 no destination ever borrows another report's link",
   cap["href"] != read_dest["href"] and "sales-report" not in cap["href"])
ok("C9 and the two unreadable states are distinct, not one rounded-up word",
   RA.DEST_CAPTURED_ONLY != RA.DEST_NO_READER
   and RA.DEST_LABELS[RA.DEST_CAPTURED_ONLY] != RA.DEST_LABELS[RA.DEST_NO_READER])

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== D. ONE HOME — the classification ladder cannot grow back in the router ==")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
ROUTER = strip_comments(read("backend/app/modules/commcalc/router.py"))
ok("D1 the router no longer counts journal statuses itself",
   'counts["parse_skip"' not in ROUTER and "counts['parse_skip'" not in ROUTER,
   "a second classification ladder is back in router.py")
ok("D2 the 0-row marker is spelled in ONE module only, and the lander dereferences it",
   "parsed 0" not in ROUTER and "_report_arrival.PARSE_SKIP_MARKER" in ROUTER,
   "router.py spells the parse marker itself instead of asking report_arrival")
ok("D3 the router DEREFERENCES this module for its tally",
   "_report_arrival.tally(" in ROUTER,
   "the per-mailbox health tally no longer reads the one home")
ok("D4 and imports it by its one name", "import report_arrival as _report_arrival" in ROUTER)

ARRIVAL_API = strip_comments(read("backend/app/modules/commcalc/arrival_api.py"))
ok("D5 the board asks the one home rather than classifying for itself",
   "_ra.row_state(" in ARRIVAL_API and "_ra.tally(" in ARRIVAL_API)
ok("D6 and it does not re-derive either verdict",
   "parsed 0" not in ARRIVAL_API and 'if st == "ok"' not in ARRIVAL_API)
MAILBOX_PAGE = read("frontend/src/app/(platform)/commcalc/email-imports/page.tsx")
ok("D8 the mailbox screen renders the states the backend names, not a list of its own",
   "recent_state_order" in MAILBOX_PAGE and "'parse_skip', '0-row parse'" not in MAILBOX_PAGE,
   "the per-mailbox chips carry their own state list again, so a state they omit is invisible there")
ok("D9 and the health payload ships those words from the one home",
   "_report_arrival.LABELS" in ROUTER and "_report_arrival.STATES" in ROUTER)
RA_SRC = strip_comments(read("backend/app/modules/commcalc/report_arrival.py"))
ok("D7 the one home reads no database and names no vendor",
   "get_supabase" not in RA_SRC and "schema(" not in RA_SRC)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== E. where the figures are shown stays the registry's answer ==")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
ok("E1 the registry answers it", callable(getattr(LIN, "reader_surface", None)))
ok("E2 an unmeasured table gets no link", LIN.reader_surface("raw_whatever") == ("", ""))
ok("E3 and None cannot crash a caller on an ingest path", LIN.reader_surface(None) == ("", ""))
ok("E4 the measured sales sources are shown by one surface",
   all(LIN.reader_surface(t)[0] for t in LIN.SALES_DISPLAY_SOURCES))
ok("E5 the surface map is DEREFERENCED from the measured set, never re-listed",
   len(set(LIN.READER_SURFACE)) == len(set(LIN.SALES_DISPLAY_SOURCES)))
ok("E6 the board asks the registry for both facts",
   "_lineage.reader_reach(" in ARRIVAL_API and "_lineage.reader_surface(" in ARRIVAL_API)
ok("E7 and holds no surface map of its own",
   "READER_SURFACE" not in ARRIVAL_API and "/commcalc/sales-report" not in ARRIVAL_API)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== F. the board is gated, to the same audience as the screen it prints filenames from ==")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
ok("F1 the endpoint asks the import-channel gate",
   "_require_import_admin(authorization, org_id)" in ARRIVAL_API,
   "the arrivals board reads a tenant's attachment names with no gate")
ok("F2 and it is org-scoped at its one read door",
   '.eq("org_id", org_id)' in ARRIVAL_API)
ok("F3 every read goes through that one door",
   len(re.findall(r"\bsb\(\)\.schema\(", ARRIVAL_API)) == 1,
   "a read written inline is a read whose org filter nothing holds in place")
AUTHORITY = strip_comments(read("backend/app/modules/commcalc/import_authority.py"))
ok("F4 the path is declared on the import-channel surface, so the authority lock sweeps it",
   '"/report-arrivals"' in AUTHORITY)
from app.modules.commcalc import import_authority as IA   # noqa: E402
ok("F5 and that declaration really matches this route",
   IA.on_surface({"path": "/api/v1/commcalc/report-arrivals"}))

PAGE = read("frontend/src/app/(platform)/commcalc/report-arrivals/page.tsx")
ok("F6 the report ships the standard filter bar", "<StandardFilterBar" in PAGE)
ok("F7 and the send bar, through the one toolbar", "<ReportShell" in PAGE)
ok("F8 the page renders the backend's verdicts rather than computing its own",
   "destination_label" in PAGE and "parsed 0" not in PAGE)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
