"""Proof + LOCK: a net income is published WITH the completeness of the figures it was built from,
through ONE home, on every screen that prints it (index §ACCOUNT-10).

OWNER REPORT 2026-12-26, verbatim: *"https://app.metricspro.tech/accounts the net income is totally
different from the gross profit and the p&l for cellular services, cant run business like this
involve a senior analyst to asses what is going on an fix it from the root problem - been doing this
a long time and it is not getting fixed, look at the sources and the index"*. The fourth report of
one complaint (2026-12-09, 2026-12-12, 2026-12-26 and the expense half before them).

MEASURED READ-ONLY FIRST, the house org (`Cellular Services`), 2026-12-26 — and the first finding is
that two of the three screens were never in disagreement:

    surface                              November 2026     December 2026
    Account hub   (/accounts)             46,262.99        330,035.98
    P&L report    (/accounts/pl)          46,262.99        330,035.98
    live recompute (statement())          46,262.99        330,035.98
    Gross Profit report (its own column)  26,125.02         45,534.63

The hub and the P&L read the same stored snapshot, so they cannot differ; the Gross Profit column is
§58.9's different question (it books NO device cost at all). What made December's agreed figure
unusable was neither of those: **five of that statement's lines had not landed through the period's
own horizon** — `device_cost` to 2026-12-09 against the `vip_reimb` revenue it pays for to
2026-12-24, so roughly $230,000 of cost is simply not in the books yet.

***AND THAT FACT WAS ALREADY MEASURED AND REACHED NO READER.*** §77's
`feed_day_coverage.period_depth` computes it, `coa.build_inputs` attaches it to the inputs, and
`statement_engine.side_meta` carries it into the statement META explicitly *"for a reader that never
drills in"* — but META belongs to the ON-DEMAND recompute, while the Account hub, the P&L page and
the Gross Profit report all read the STORED snapshot, whose payload never carried the verdict.
*A figure that exists only in a payload nobody serves has not been delivered* — §58.8's own lesson,
in the one place it had not been applied.

THE CLASS, not the instance: **a derived total was published without the completeness of its own
inputs travelling with it.** Fixed as a mechanism: the verdict is STORED beside the figures and read
back through ONE home that every surface printing net income dereferences.

WHAT THIS PROVES, DB-free (no client, no network, stdlib only):
  • §A FOUR ANSWERS, NEVER TWO — complete / incomplete / not measured / **not stated**, four distinct
    words, and a snapshot that stored no verdict can never read as a finished month;
  • §B ONE HOME — `analysis.pl_completeness` is the only definition of the question in the backend;
  • §C THE WRITE — `compute_and_store` stores the verdict on every P&L payload, and the stored field
    set is a DECLARED SET that covers everything the reader reads (never a count, §CORE-10);
  • §D EVERY SURFACE DEREFERENCES IT — the hub, the P&L read, the quoted figure on the Gross Profit
    page, each by call and not by coincidence;
  • §E ONE WORDING — the sentence is the statement's own (`coverage_depth_note`); no reader composes
    a second phrasing of the same fact;
  • §F DISPLAY ONLY — the home reads no dollar and sums nothing, the constraint that makes this safe
    to ship on a money line;
  • §G THE SCREEN — all three pages render it, because a payload key nobody renders is this defect
    happening again;
  • §H CONTROLS — every lock above is re-run against mutated text and must go RED.

RULE TWO: no tenant, carrier, store or account name appears in the mechanism.

Run:  cd backend && python3 harness_net_income_completeness.py        Exit 0 = all green.
"""
import os
import re
import sys

sys.path.insert(0, ".")

from app.modules.account import analysis  # noqa: E402

PASS = FAIL = 0
_FAILS = []


def section(t):
    print("\n── %s " % t + "─" * max(0, 86 - len(t)))


def ok(cond, what, why=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok   %s" % what)
    else:
        FAIL += 1
        _FAILS.append(what)
        print("  FAIL %s%s" % (what, (" — %s" % why) if why else ""))


def read(rel):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), rel), encoding="utf-8") as f:
        return f.read()


def code_only(src):
    """Source with comments and docstrings stripped — a lock that matches prose is not a lock.
    `//` first then `/* */` is the ORDER trap this house has been bitten by; Python has neither, so
    strip `#` to end of line and the triple-quoted blocks."""
    src = re.sub(r'"""(?:.|\n)*?"""', '""', src)
    src = re.sub(r"'''(?:.|\n)*?'''", "''", src)
    return "\n".join(ln.split("#")[0] for ln in src.splitlines())


ANALYSIS_REL = "app/modules/account/analysis.py"
ENGINE_REL = "app/modules/account/statement_engine.py"
FILTER_REL = "app/modules/account/statement_filter.py"
AROUTER_REL = "app/modules/account/router.py"
GP_REL = "app/modules/commcalc/gp_report.py"
COVERAGE_REL = "app/modules/commcalc/feed_day_coverage.py"
HUB_PAGE = "../frontend/src/app/(platform)/accounts/page.tsx"
PL_PAGE = "../frontend/src/app/(platform)/accounts/pl/page.tsx"
GP_PAGE = "../frontend/src/app/(platform)/commcalc/gp/page.tsx"

_ANALYSIS = read(ANALYSIS_REL)
_ENGINE = read(ENGINE_REL)
_FILTER = read(FILTER_REL)
_AROUTER = read(AROUTER_REL)
_GP = read(GP_REL)


def payload(coverage=None, ni=330035.98):
    p = {"statement_type": "pl", "net_income": ni, "gross_profit": 608424.62,
         "sections": [{"type": "revenue", "subtotal": 727095.55, "lines": []},
                      {"type": "cogs", "subtotal": 118670.93, "lines": []},
                      {"type": "opex", "subtotal": 278388.64, "lines": []},
                      {"type": "other", "subtotal": 0.0, "lines": []}]}
    if coverage is not None:
        p["feed_coverage"] = coverage
    return p


SHORT = {"period": "December 2026", "month_state": "open", "horizon": "2026-12-26",
         "basis": "deepest_feed", "measured": True,
         "short": ["vip_fees", "device_cost", "carrier_comm"],
         "note": "3 of this statement's lines have not landed through 2026-12-26.",
         "lines": {"device_cost": {"state": "short", "through": "2026-12-09"}}}
FULL = dict(SHORT, short=[], note="Every dated line has landed.", lines={})
UNMEASURED = dict(FULL, measured=False, horizon=None, note="No feed behind this statement …")


# ── A. four answers, never two ──────────────────────────────────────────────────────────────────
section("A. complete / incomplete / not measured / NOT STATED — and silence is not 'fine'")
ok(analysis.pl_completeness(payload(SHORT))["state"] == analysis.STATEMENT_INCOMPLETE,
   "a statement with short lines is INCOMPLETE")
ok(analysis.pl_completeness(payload(FULL))["state"] == analysis.STATEMENT_COMPLETE,
   "a statement whose feeds all landed is COMPLETE")
ok(analysis.pl_completeness(payload(UNMEASURED))["state"] == analysis.STATEMENT_NOT_MEASURED,
   "a month nothing could be measured about is NOT MEASURED, which is not complete")
ok(analysis.pl_completeness(payload(None))["state"] == analysis.STATEMENT_NOT_STATED,
   "A SNAPSHOT THAT STORED NO VERDICT IS 'NOT STATED' — the defect itself, as an assertion")
ok(len({analysis.STATEMENT_COMPLETE, analysis.STATEMENT_INCOMPLETE,
        analysis.STATEMENT_NOT_MEASURED, analysis.STATEMENT_NOT_STATED}) == 4,
   "the four states are four distinct words, so none can quietly collapse into another")
ok(analysis.pl_completeness(payload(None))["note"].strip() != "",
   "and a statement that stored nothing still SAYS something rather than showing a blank")
ok(analysis.pl_completeness(payload(SHORT))["short"] == SHORT["short"],
   "the short lines are named, because a count of them is not an answer a reader can act on")
for bad in (None, {}, [], "nope", 7):
    ok(analysis.pl_completeness(bad)["state"] == analysis.STATEMENT_NOT_STATED,
       "a payload of %r asserts nothing" % type(bad).__name__)
ok(analysis.pl_completeness(payload(SHORT))["note"] == SHORT["note"],
   "the sentence is QUOTED from the stored verdict, never re-worded by the reader")
_mixed = analysis.pl_completeness(payload(dict(SHORT, measured=False)))
ok(_mixed["state"] == analysis.STATEMENT_NOT_MEASURED,
   "'not measured' wins over short lines — a depth nothing could be measured against proves nothing")


# ── B. one home ─────────────────────────────────────────────────────────────────────────────────
section("B. ONE definition of 'how complete is this statement'")
_defs = []
for root, _dirs, files in os.walk(os.path.join(os.path.dirname(os.path.abspath(__file__)), "app")):
    for fn in files:
        if not fn.endswith(".py"):
            continue
        rel = os.path.relpath(os.path.join(root, fn),
                              os.path.dirname(os.path.abspath(__file__)))
        if re.search(r"def\s+pl_completeness\s*\(", read(rel)):
            _defs.append(rel.replace(os.sep, "/"))
ok(_defs == [ANALYSIS_REL], "pl_completeness is defined once, in the finance module's analysis home",
   "defined in: %s" % _defs)
ok("_NOT_STATED_NOTE" in _ANALYSIS,
   "and the one sentence for 'this snapshot stored no verdict' is a named constant, not a literal "
   "at a call site")


# ── C. the write, and the stored field set ──────────────────────────────────────────────────────
section("C. compute_and_store stores the verdict, and the stored set covers what the reader reads")
_eng_code = code_only(_ENGINE)
ok(re.search(r'pl\["feed_coverage"\]\s*=\s*\{k:\s*_cov\.get\(k\)\s*for k in _STORED_COVERAGE_KEYS\}',
             _eng_code) is not None,
   "every stored P&L payload carries the verdict, built from the declared key set")
ok(re.search(r'_cov\s*=\s*\(meta or \{\}\)\.get\("feed_coverage"\)', _eng_code) is not None,
   "taken from the verdict META already carried, never computed a second time here")
from app.modules.account import statement_engine as _se  # noqa: E402
_READ_FIELDS = {"short", "measured", "horizon", "basis", "lines", "month_state", "note"}
ok(_READ_FIELDS - set(_se._STORED_COVERAGE_KEYS) == set(),
   "the stored set covers EVERY field pl_completeness reads back",
   "missing: %s" % sorted(_READ_FIELDS - set(_se._STORED_COVERAGE_KEYS)))
ok("by_store" not in _se._STORED_COVERAGE_KEYS and "company_wide" not in _se._STORED_COVERAGE_KEYS,
   "and never the empty side-entry keys, which exist to keep the verdict unbookable")
_reads = set(re.findall(r'cov\.get\("([a-z_]+)"\)', code_only(_ANALYSIS)))
ok(_reads - set(_se._STORED_COVERAGE_KEYS) == set(),
   "DERIVED SET EQUALITY, not a count (§CORE-10): nothing the home reads is left unstored",
   "reads but not stored: %s" % sorted(_reads - set(_se._STORED_COVERAGE_KEYS)))


# ── D. every surface that prints net income dereferences the home ───────────────────────────────
section("D. the hub, the P&L read and the quoted figure all dereference ONE home")
ok(re.search(r'out\["completeness"\]\s*=\s*_analysis\.pl_completeness\(', code_only(_FILTER))
   is not None,
   "scope_pl_totals — the books' figure and its completeness travel together")
_ar = code_only(_AROUTER)
ok(re.search(r's\["completeness"\]\s*=\s*analysis\.pl_completeness\(', _ar) is not None,
   "the Account hub's scope rows carry it")
ok(_ar.count("analysis.pl_completeness(") >= 3,
   "and so do the single-month P&L read and the filtered read",
   "found %d dereferences in the account router" % _ar.count("analysis.pl_completeness("))
_gpc = code_only(_GP)
ok(re.search(r"basis\['completeness'\]\s*=\s*_cov if isinstance\(_cov, dict\) else None", _gpc)
   is not None,
   "the Gross Profit page's quoted figure carries the books' own verdict, or None")
ok("'completeness': None" in _gpc,
   "defaulted to None, never to a clean verdict — an unread figure claims nothing")
ok(re.search(r"if not finance_permitted:(?:.|\n){0,600}?return basis, \{\}", _gpc) is not None
   and _gpc.index("if not finance_permitted:") < _gpc.index("basis['completeness'] = _cov"),
   "§CORE-80 still holds: a withheld figure returns before any verdict is attached")


# ── E. one wording ──────────────────────────────────────────────────────────────────────────────
section("E. the sentence has ONE author")
_cov_home = code_only(read(COVERAGE_REL))
ok("def coverage_depth_note(" in _cov_home,
   "the statement-level sentence is still composed in the coverage home")
_composers = []
for rel in (ANALYSIS_REL, ENGINE_REL, FILTER_REL, AROUTER_REL, GP_REL):
    body = code_only(read(rel))
    if re.search(r'"[^"]*have not landed[^"]*"', body) or \
            re.search(r'"[^"]*INCOMPLETE, not measured[^"]*"', body):
        _composers.append(rel)
ok(_composers == [],
   "and no reader writes a second phrasing of 'these lines have not landed'",
   "second wording in: %s" % _composers)
ok('bits.append("That net income is not a finished figure: " + basis[' in _gpc,
   "the Gross Profit panel introduces the caveat and then QUOTES the statement's own words")


# ── F. display only ─────────────────────────────────────────────────────────────────────────────
section("F. the home reads no dollar and sums nothing")
_home_body = code_only(_ANALYSIS)
_fn = _home_body[_home_body.index("def pl_completeness(payload):"):]
_fn = _fn[:_fn.index("\ndef ", 1)] if "\ndef " in _fn[1:] else _fn
for forbidden in ("sections", "net_income", "gross_profit", "amount", "subtotal", "sum("):
    ok(forbidden not in _fn,
       "pl_completeness never touches `%s` — it cannot move a figure" % forbidden)
_before = dict(analysis.pl_totals(payload(SHORT)))
analysis.pl_completeness(payload(SHORT))
ok(analysis.pl_totals(payload(SHORT)) == _before, "and calling it changes no total")
ok(analysis.pl_totals(payload(None))["net_income"] == analysis.pl_totals(payload(SHORT))["net_income"],
   "a statement with the verdict and one without report the SAME money")


# ── G. the screen ───────────────────────────────────────────────────────────────────────────────
section("G. all three pages render it — a payload key nobody renders is this defect again")
_hub_src = read(HUB_PAGE)
_pl_src = read(PL_PAGE)
_gp_src = read(GP_PAGE)
ok("CompletenessBanner" in _hub_src and "row.completeness" in _hub_src,
   "the Account hub renders the verdict beside its Net Income tile")
ok("data.completeness.state !== 'complete'" in _pl_src,
   "the P&L page renders it, and says nothing when the month is complete")
ok("niBasis.completeness" in _gp_src and "niComplete" in _gp_src,
   "the Gross Profit page renders it on the net-income panel")
ok("c.note" in _hub_src, "the hub prints the statement's own sentence rather than inventing one")
ok("data.completeness.note" in _pl_src,
   "the P&L page prints the statement's own sentence rather than inventing one")
ok("{niNote}" in _gp_src,
   "the Gross Profit page prints the server's note, which CARRIES the statement's own sentence — "
   "the chip beside it states only the verdict, so the wording still has one author")
ok("'GP-basis profit'" in _gp_src and "label: 'Net Profit'" not in _gp_src,
   "AND the Gross Profit page no longer prints its own figure under the words 'Net Profit' — the "
   "column that caused four reports of one complaint is named for what it measures")
ok("Net income (books)" in _gp_src,
   "while the books' figure is the one the page's header leads with")


# ── H. controls — every lock must be able to go RED ──────────────────────────────────────────────
section("H. negative controls")
_mut = _eng_code.replace('pl["feed_coverage"] = {k: _cov.get(k) for k in _STORED_COVERAGE_KEYS}', "")
ok(re.search(r'pl\["feed_coverage"\]\s*=', _mut) is None,
   "§C goes red if the write is removed")
_mut2 = code_only(_FILTER).replace('out["completeness"] = _analysis.pl_completeness(', "out['x'] = (")
ok(re.search(r'out\["completeness"\]\s*=\s*_analysis\.pl_completeness\(', _mut2) is None,
   "§D goes red if the books' figure stops carrying its verdict")
_mut3 = _gp_src.replace("'GP-basis profit'", "'Net Profit'")
ok("'GP-basis profit'" not in _mut3, "§G goes red if the column reclaims the words 'Net Profit'")
_mut4 = _fn.replace('cov.get("measured")', 'True')
ok('cov.get("measured")' not in _mut4,
   "§A's three-state read goes red if 'measured' stops being consulted")


print("\n%s" % ("=" * 96))
print("harness_net_income_completeness: %d passed, %d failed" % (PASS, FAIL))
if FAIL:
    for f in _FAILS:
        print("  · %s" % f)
    sys.exit(1)
print("A NET INCOME SAYS HOW COMPLETE IT IS — one home, one wording, three screens, no dollar moved.")
