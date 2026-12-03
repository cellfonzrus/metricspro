"""LOCK — what a DECLARED report's name and key are allowed to CAPTURE (§CORE-67.2 / .3).

WHY THIS IS NOT IN `harness_report_declaration.py`, where it was first written. That harness is
DB-free AND DEPENDENCY-free, and it runs in `carrier-vocab-guard`, a CI job that installs nothing.
These checks ask the ROUTER, whose import chain reaches fastapi, so putting them there made the
whole harness die with ModuleNotFoundError before check one — caught by
`harness_ci_pipefail_lock.py`, which is exactly the hole it exists to close. So the subject that
needs the backend installed lives here, in a job that installs it, and the declaration harness keeps
the property that lets it run anywhere.

WHAT WENT WRONG (security pass 2026-12-03). A declaration began deriving filename rules, and its
name and key collided with the platform's own vocabulary. Measured with the REAL matcher:

  · a report labelled 'Sales' derived the glob '*sales*', and derived rules were tried BEFORE the
    built-in core-feed fallbacks, so `My Sales Transaction Details.xlsx` stopped reaching
    `daily_sales`. The money feed answers 'empty'/non-terminal, is re-attempted every sweep forever,
    and nothing reads as a failure — the §19.19 shape.
  · the same glob captured `Payroll Sales Tax.pdf`, which had previously been surfaced as UNROUTED.
    The one-home docstring warned of exactly that and then permitted it, because '*sales*' has a
    word in it.
  · a report key is a free-form slug, so a report labelled 'Daily Sales' has key `daily_sales` —
    which IS a built-in upload type. `_deliver_to_portal_report` is asked BEFORE `upload_file`, so
    it would divert every attachment the tenant's OWN explicit rule sends to the sales feed.
  · and `report_specs` deduped a repeated report key only ACROSS sources, so two declarations of one
    key on ONE source both survived and the sweep booked under the LAST while the editor and the
    workflow board showed the FIRST.

Everything here is measured against the real `_report_name_glob`, `_auto_portal_report_patterns`,
`_deliver_to_portal_report`, `ftp_sweep.match_upload_type`, `report_specs` and
`report_declaration.rows` — never a restatement of their rules. The editor's two numbers are
asserted EQUAL to the router's, which IS the dereference: `report_declaration` cannot import the
router without a cycle, so if either side moves, this build fails.

Run:  cd backend && python3 harness_declared_report_capture.py      Exit 0 = all green.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
_HERE = os.path.dirname(os.path.abspath(__file__))

from app.modules.commcalc import pos_report_sweep as sweep                         # noqa: E402
from app.modules.commcalc import report_declaration as rd                          # noqa: E402
from app.modules.commcalc import router as _R                                      # noqa: E402
from app.modules.commcalc.ftp_sweep import match_upload_type as _match              # noqa: E402

PASS = FAIL = 0


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  \u2713 %s" % msg)
    else:
        FAIL += 1
        print("  \u2717 %s" % msg)


print(__doc__.strip().splitlines()[0])
print("=" * 96)
print("\n── the name and key a declaration may claim (§CORE-67) " + "─" * 40)



for _weak in ("Sales", "KPI", "Report", "Data", "x"):
    ok(_R._report_name_glob(_weak) == "",
       "a name too weak to be a filename rule derives NO glob: %r" % _weak)
ok(_R._report_name_glob("Chargebacks") == "*chargebacks*",
   "a single word long enough to BE a name still derives one (the live 'Chargebacks' label)")
ok(_R._report_name_glob("Employee KPI") == "*employee*kpi*",
   "two words derive the glob they always did")
ok(_R._report_name_glob("Worker Sales By Product/Category")
   == "*worker*sales*by*product*category*",
   "...and a long live label is unchanged")
ok(_R._report_name_glob("") == "" and _R._report_name_glob(None) == "",
   "a name with no word in it still derives nothing, and never '**'")
ok(_R._MIN_SINGLE_WORD_GLOB >= len("sales") + 1,
   "the single-word floor is above 'sales', which is the word that caused this")

# THE EDITOR SAYS IT WHERE A PERSON CAN STILL CHANGE THE NAME — and its two numbers are the
# ROUTER's, asserted equal rather than hoped to be. `report_declaration` cannot import the router
# (cycle), so this equality IS the dereference: if either side moves, the build fails here.
ok(tuple(_R.BUILTIN_UPLOAD_TYPES) == rd.RESERVED_KEYS,
   "the editor's reserved-key list is the router's built-in upload types, exactly")
ok(rd.MIN_SINGLE_WORD_NAME == _R._MIN_SINGLE_WORD_GLOB,
   "the editor's single-word floor is the router's, exactly")
for _lbl, _key, _want in (("Daily Sales", "daily_sales", "rename this report"),
                          ("Sales", "sales_x", "too short to become a filename rule"),
                          ("Employee KPI", "employee_kpi", None)):
    _probs = rd.row({"key": _key, "label": _lbl}, None, "pos_report")["problems"]
    _hit = [x for x in _probs if _want and _want in x]
    ok(bool(_hit) if _want else not [x for x in _probs
                                     if "rename this report" in x or "too short" in x],
       "the editor %s about %r" % ("warns" if _want else "says nothing", _lbl))
for _n in ("Sales", "KPI", "Report", "Chargebacks", "Employee KPI", "", "x", "Worker Sales"):
    ok(bool(_R._report_name_glob(_n)) == rd._name_is_distinctive(_n),
       "editor and router agree about %r — one rule, two surfaces" % _n)

# THE ORDER. The built-in core-feed fallbacks must be tried BEFORE the derived rules.
_derived = _R._auto_portal_report_patterns(
    {"worker_kpi": {"src": {"id": "s1"}, "spec": {"key": "worker_kpi", "label": "Employee KPI"}}})
_assembled = [] + _R._BUILTIN_FEED_FALLBACK_PATTERNS + _derived
ok(_match("My Sales Transaction Details.xlsx", _assembled) == "daily_sales",
   "the core sales feed keeps its own file when a report is declared beside it")
ok(_match("Employee KPI Nov 2026.pdf", _assembled) == "worker_kpi",
   "...and the declared report still gets its own, so the order costs nothing")
_sales_named = [{"pattern": _R._report_name_glob("Sales") or "*__none__*",
                 "upload_type": "sales_kpi", "auto": True}]
ok(_match("My Sales Transaction Details.xlsx",
          _R._BUILTIN_FEED_FALLBACK_PATTERNS + _sales_named) == "daily_sales",
   "a report LABELLED 'Sales' cannot take the sales feed's file")
ok(_match("Payroll Sales Tax.pdf", _R._BUILTIN_FEED_FALLBACK_PATTERNS + _sales_named) is None,
   "...nor capture a payroll file, which goes back to being surfaced as unrouted")
_src_text = open(os.path.join(_HERE, "app/modules/commcalc/router.py"), encoding="utf-8").read()
ok("_BUILTIN_FEED_FALLBACK_PATTERNS + (_auto_pats or [])" in _src_text,
   "the mail sweep assembles built-ins BEFORE derived rules (the order, locked in source)")
ok("(_auto_pats or []) + _BUILTIN_FEED_FALLBACK_PATTERNS" not in _src_text,
   "...and the old order cannot come back")

# THE NAMESPACE. A declared key may not shadow a platform upload type.
_routes = {"daily_sales": {"src": {"id": "s1", "processor": "pos_report"},
                           "spec": {"key": "daily_sales", "label": "Daily Sales"}}}
ok(_R._deliver_to_portal_report(None, "org", "daily_sales", b"x", _routes) is None,
   "a declared report keyed like a BUILT-IN upload type never intercepts it")
for _bt in _R.BUILTIN_UPLOAD_TYPES:
    if _R._deliver_to_portal_report(None, "org", _bt, b"x",
                                    {_bt: {"src": {"id": "s"}, "spec": {"key": _bt}}}) is not None:
        ok(False, "built-in upload type %r can still be shadowed" % _bt)
        break
else:
    ok(True, "...for EVERY built-in upload type, not just the one that was reported")
ok(_R._deliver_to_portal_report(None, "org", "worker_kpi", b"x", {}) is None,
   "an upload type that is not a declared report is still left to the ordinary pipeline")
ok((_R._deliver_to_portal_report(None, "org", "worker_kpi", b"x", {"worker_kpi": None}) or {})
   .get("status") == "error",
   "...and a key two SOURCES declare is still refused by name, as before")

# ONE ANSWER TO "THE DECLARED REPORTS OF THIS SOURCE". `report_specs` deduped by key only ACROSS
# sources, so two rows with one key on ONE source fell through and the LAST won — while the editor
# and the board showed the FIRST. Measured: GP mapped to 'margin' on screen and booked as 'takings'.
_dup = {"processor": "pos_report", "portal_reports": [
    {"key": "worker_kpi", "label": "KPI A", "line_map": {"GP": "margin"}},
    {"key": "worker_kpi", "label": "KPI B", "line_map": {"GP": "takings"}}]}
_specs = sweep.report_specs("pos_report", src_row=_dup)
_decl = rd.rows(_dup)
ok(len(_specs) == 1 and len(_decl) == 1,
   "a key declared twice on ONE source is one report, not two")
ok(_specs[0]["label"] == _decl[0]["label"] == "KPI A",
   "...and the sweep's answer is the SAME declaration the editor and the board show (first wins)")
ok(_specs[0].get("line_map") == {"GP": "margin"},
   "...so the mapping that books the money is the one a person was shown")


print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
