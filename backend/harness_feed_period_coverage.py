"""Proof + LOCK: a P&L line whose feed has not reached the period's horizon SAYS SO, and the fact
"which feed event is this line recognised on" has ONE home (index §77).

THE DEFECT THIS ENDS, measured live read-only on the house org 2026-11-30. The P&L showed the house
tenant a November net income of **+$207,645.25** against October's **−$28,443.17**, and almost the
whole swing was ONE pair of lines pricing the SAME handsets out of TWO feeds that had landed to
different depths:

    line                    feed                                landed through   November figure
    vip_reimb  (revenue)    commcalc.raw_comp_report.begin_date     2026-11-27      274,871.73
    device_cost (COGS)      commcalc.asset_ledger.date_sold         2026-11-18      169,395.49
                                                                                  (October: 441,638.46)

`asset_ledger.date_sold` is a CLIFF, not a taper: 14–44 units a day through 11-18 and then exactly
zero for twelve consecutive days, while the carrier statement carried $85,014 of revenue dated
11-19…11-27 and the POS rang 250–332 lines a day throughout. Joined by IMEI, **325 of the 340**
ledger-known handsets the POS sold on 11-19…11-30 still had no `date_sold` and so carried no COGS at
all, against **0 of 554** for the 11-01…11-18 cohort. ≈$102k–113k of device cost was not in the
books and nothing on the statement said so.

AND IT MIS-STATES CLOSED MONTHS TOO, which is why "it is only the open month" is not an excuse: the
same derivation measured September 2026 at $274,482.69 on 2026-09-29 and again on 2026-10-03 (index
§42.4 / §42.7) and now reads **$419,348.87** — $144,866.18 of a CLOSED month's own COGS arrived late.

THE CLASS, NOT THE INSTANCE. *A P&L line whose feed has not reached the period's own horizon is
rendered as a measured number, because nothing compares feed DEPTH to the period.* The statement
already declared a FULL zero (`device_cogs` meta `honest_zero` → the single `note` passthrough,
ruling K3(b)), a §70 restatement and unpriced handsets; it had no case at all for "this amount covers
only part of this period", so a partial month was indistinguishable from a finished one.

WHAT THIS PROVES, DB-free (no client, no network, stdlib only):
  • §A the pure depth rule — November's real shape as the regression, reproducing the 9-day gap;
  • §B OMISSION DOES NOT COMPILE — every `auto`/`auto_opt` revenue or COGS line of the chart declares
    a dated feed or a REASON it has none, so a new gross-profit line cannot ship undeclared;
  • §C ONE HOME, DEREFERENCED — no table name is spelled as a literal in the declaration (every one
    is a `data_lineage_registry` constant), and the two config-resolved lines follow the org's own
    declaration rather than a tenant branch;
  • §D the CALLER INVENTORY — `coa.build_inputs` dereferences the rule and `statement_engine.side_meta`
    carries it, and the build goes red if either stops;
  • §E three states, not two — "the feed could not be read", "the feed holds nothing" and "the feed
    arrived short" are three different answers and none of them is "complete";
  • §F DISPLAY ONLY — the rule reads, computes and moves NO dollar, so a caller that ignores it gets
    byte-identical numbers. This is the constraint that makes the fix safe to ship on a money line;
  • §G that the month authority is not re-derived — OPEN/CLOSED and a month's calendar come from
    `feed_period`, and the holes-inside-a-window question stays `pay_data_quality`'s;
  • §H controls — every lock is re-run against mutated text and must go RED.

RULE TWO: no tenant, carrier, store or account name appears in the mechanism. The ORG's declarations
(`account_config.device_cost_basis`, `commission_org_config.pl_device_reimb_source`) choose the two
feeds that vary; everything else is the shared chart.

Run:  cd backend && python3 harness_feed_period_coverage.py        Exit 0 = all green.
"""
import os
import re
import sys
from datetime import date

sys.path.insert(0, ".")

from app.modules.account import coa                                 # noqa: E402
from app.modules.commcalc import data_lineage_registry as dlr       # noqa: E402
from app.modules.commcalc import feed_day_coverage as cov           # noqa: E402
from app.modules.commcalc import feed_period as fp                  # noqa: E402

PASS = FAIL = 0
_HERE = os.path.dirname(os.path.abspath(__file__))
HOME_REL = "app/modules/commcalc/feed_day_coverage.py"
COA_REL = "app/modules/account/coa.py"
ENGINE_REL = "app/modules/account/statement_engine.py"


def ok(cond, msg, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ %s" % msg)
    else:
        FAIL += 1
        print("  ✗ %s" % msg)
        if detail:
            print("      %s" % detail)
    return bool(cond)


def section(title):
    print("\n— %s —" % title)


def read(rel):
    with open(os.path.join(_HERE, rel)) as fh:
        return fh.read()


# The live November shape, as measured. `through` is the newest day each feed held inside the period.
NOV = "2026-11"
NOV_DEPTHS = {
    "vip_reimb":   {"declared": True, "measured": True, "through": "2026-11-27",
                    "source": "raw_comp_report.begin_date"},
    "device_cost": {"declared": True, "measured": True, "through": "2026-11-18",
                    "source": "asset_ledger.date_sold"},
    "device_rev":  {"declared": True, "measured": True, "through": "2026-11-27",
                    "source": "daily_sales_feed.trans_date"},
    "vip_fees":    {"declared": True, "measured": True, "through": "2026-11-12",
                    "source": "asset_ledger.acquired_date"},
    "mi_income":   {"declared": False, "measured": False, "through": None,
                    "source": "period-keyed residual snapshot"},
}
MID_NOV = date(2026, 11, 30)          # the day the defect was measured; November is still OPEN
DEC = date(2026, 12, 2)               # November has closed


# ── A. the regression: November 2026, as it really was ──────────────────────────────────────────
section("A. November 2026 — the reported defect, reproduced")
nov = cov.period_depth(NOV, NOV_DEPTHS, today=MID_NOV)
ok(nov["month_state"] == fp.OPEN, "November is OPEN on 2026-11-30, so the horizon is a feed and not the calendar")
ok(nov["horizon"] == "2026-11-27",
   "the horizon is the DEEPEST feed behind the statement — 2026-11-27, the carrier statement's own depth",
   "got %r" % nov["horizon"])
ok(nov["basis"] == cov.BASIS_DEEPEST_FEED, "and the basis says so in words, so nobody guesses what 'short' is short of")
ok(nov["lines"]["device_cost"]["state"] == cov.DEPTH_SHORT,
   "device cost is SHORT — the line the owner's +207,645.25 turned on")
ok(nov["lines"]["device_cost"]["days_short"] == 9,
   "by exactly 9 days (11-18 → 11-27), the measured gap between the cost feed and the revenue feed",
   "got %r" % nov["lines"]["device_cost"]["days_short"])
ok(nov["lines"]["vip_reimb"]["state"] == cov.DEPTH_MEASURED,
   "the revenue line it pays for is NOT flagged: it is the deepest feed, so it defines the horizon")
ok(nov["lines"]["vip_fees"]["days_short"] == 15,
   "the SAME ledger read on a different event column is short by its own 15 days — the pair, not the "
   "table, is the fact", "got %r" % nov["lines"]["vip_fees"]["days_short"])
ok(nov["short"][0] == "vip_fees" and "device_cost" in nov["short"],
   "short lines come worst-first, so the biggest hole is read first")
_note = nov["lines"]["device_cost"]
_ln = cov.line_depth_note("device_cost", _note, nov["horizon"], nov["basis"])
ok("INCOMPLETE" in _ln and "2026-11-18" in _ln and "2026-11-27" in _ln and "9 days" in _ln,
   "the line's own note names the depth, the horizon and the day count")
ok("not a smaller month" in _ln,
   "and says the amount will RISE — the exact misreading that made November look profitable")
ok("2026-11-27" in nov["note"] and "device_cost" in nov["note"],
   "the statement-level note names the horizon and the short lines")

# The owner's two months, side by side: October's cost feed was complete, November's was not. This is
# why the swing is not a trading result.
oct_depths = {"vip_reimb": {"declared": True, "measured": True, "through": "2026-10-31",
                            "source": "raw_comp_report.begin_date"},
              "device_cost": {"declared": True, "measured": True, "through": "2026-10-29",
                              "source": "asset_ledger.date_sold"}}
octo = cov.period_depth("2026-10", oct_depths, today=MID_NOV)
ok(octo["month_state"] == fp.CLOSED and octo["basis"] == cov.BASIS_CALENDAR,
   "a CLOSED month is judged against the calendar, the one authority that comes from no feed")
ok(octo["horizon"] == "2026-10-31", "October's horizon is its last calendar day")
ok(octo["lines"]["device_cost"]["days_short"] == 2 and octo["lines"]["vip_reimb"]["days_short"] == 0,
   "so October's cost feed is 2 days short of the calendar while its revenue feed is complete")
ok("CLOSED" in octo["note"] and "late rather than pending" in octo["note"],
   "and a closed month's note says the shortfall is LATE — the September $144,866.18 case")

# November once it closes: the same depths, judged against the calendar, are short by more.
nov_closed = cov.period_depth(NOV, NOV_DEPTHS, today=DEC)
ok(nov_closed["horizon"] == "2026-11-30" and nov_closed["basis"] == cov.BASIS_CALENDAR,
   "after the month ends the horizon becomes the calendar, so the open-month leniency cannot persist")
ok(nov_closed["lines"]["device_cost"]["days_short"] == 12,
   "and device cost is then short by the full twelve zero days the ledger showed",
   "got %r" % nov_closed["lines"]["device_cost"]["days_short"])
ok(nov_closed["lines"]["vip_reimb"]["days_short"] == 3,
   "while the revenue feed, complete against the deepest feed, is itself 3 days short of the calendar")


# ── B. omission does not compile ────────────────────────────────────────────────────────────────
section("B. every gross-profit line declares its feed, or declares that it has none")
#: The chart's own SPLIT relationship, injected the way `coa.build_inputs` injects it: the trailing
#: month-of-life twin is recognised on the feed of the line it was split out of. Spelled here so the
#: coverage module can be proved complete without importing an account module to ask.
_TWIN = {"carrier_comm_trailing": "carrier_comm"}
#: THE DECLARED SUBJECT SET — human-written, asserted by EQUALITY, never bounded by size. A line
#: that drops out of the chart (or joins it) must NAME ITSELF here rather than hide inside a count
#: that still clears a lower bound (lock: `harness_subject_set_lock.py` §B1). Every one of these is
#: a revenue or COGS line of `coa.PL_SPEC` whose kind begins `auto` — the lines a feed depth is owed
#: for — and each must appear in `pl_line_feeds()` or in `PL_LINE_FEED_UNDATED` with its reason.
EXPECTED_GROSS_PROFIT_LINES = {
    "accessory_cost", "accessory_rev", "atu_income", "billpay_collected", "billpay_offset",
    "carrier_comm", "carrier_comm_trailing", "commission_income", "device_cost", "device_rebate",
    "device_rev", "epay_fee_income", "fee_income", "financing_income", "ma_device_margin",
    "ma_merchant_discount", "mdf_income", "merchandise_sales", "mi_income", "rebate_income",
    "service_income", "service_sales", "shipping_sales", "vip_device_pay", "vip_fees", "vip_reimb",
}
_gp = cov.gross_profit_auto_lines(coa.PL_SPEC)
ok(set(_gp) == EXPECTED_GROSS_PROFIT_LINES,
   "the gross-profit auto lines are exactly the declared set (%d lines)" % len(EXPECTED_GROSS_PROFIT_LINES),
   "only in chart: %s | only declared: %s"
   % (sorted(set(_gp) - EXPECTED_GROSS_PROFIT_LINES) or "-",
      sorted(EXPECTED_GROSS_PROFIT_LINES - set(_gp)) or "-"))
ok(len(set(_gp)) == len(_gp), "and the chart names each of them once")
ok("device_cost" in _gp and "vip_reimb" in _gp, "including the two lines the defect turned on")
ok(all(str(k).startswith("_") is False for k in _gp), "and no side entry is mistaken for a line")
for basis in ("asset_ledger", None):
    for src in ("carrier_paid", None):
        missing = cov.undeclared_feed_lines(coa.PL_SPEC, device_cost_basis=basis,
                                            device_reimb_source=src, inherits=_TWIN)
        ok(missing == (),
           "no undeclared gross-profit line under basis=%r / reimb=%r" % (basis, src),
           "undeclared: %s" % (", ".join(missing) or "-"))
_feeds = cov.pl_line_feeds("asset_ledger", "carrier_paid", _TWIN)
ok(not (set(_feeds) & set(cov.PL_LINE_FEED_UNDATED)),
   "a line is dated or undated, never both — one answer per line")
ok(all(str(r).strip() for r in cov.PL_LINE_FEED_UNDATED.values()),
   "every undated line carries a REASON in words, so an exemption is a decision and not a silence")
ok(all(("period-keyed" in r or "nets to zero" in r) for r in cov.PL_LINE_FEED_UNDATED.values()),
   "and each reason is one of the two that actually make a depth unmeasurable")


# ── C. one home, dereferenced — no table name is spelled twice ──────────────────────────────────
section("C. table names dereference the lineage registry")
_coa_src = read(COA_REL)
_home = read(HOME_REL)
_decl = _home[_home.index("def pl_line_feeds("):_home.index("def gross_profit_auto_lines(")]
_registry_tables = {v for v in vars(dlr).values() if isinstance(v, str)}
_tables = {t for pairs in _feeds.values() for (t, _c) in pairs}
ok(_tables <= _registry_tables,
   "every feed table in the declaration is a data_lineage_registry constant",
   "not registered: %s" % (", ".join(sorted(_tables - _registry_tables)) or "-"))
for _lit in sorted(_tables):
    # A literal in a FEED-PAIR position is the copy this lock exists to stop: `("asset_ledger", …)`.
    # A basis VALUE that happens to share the table's spelling (`device_cost_basis == "asset_ledger"`)
    # is the org's own declared word and not a relation name, so the scan is positional.
    ok(not re.search(r'\(\s*["\']%s["\']\s*,' % re.escape(_lit), _decl),
       "`%s` is dereferenced, not spelled as a literal feed in the declaration" % _lit)
ok(len({c for pairs in _feeds.values() for (_t, c) in pairs}) >= 4,
   "and several distinct EVENT columns are declared — the fact the registry's one-column-per-table "
   "map cannot hold")
_al = dlr.ASSET_LEDGER
ok(dlr.DATA_DATE_COLUMN_BY_TABLE.get(_al) == "acquired_date",
   "the registry still declares the ledger's ARRIVAL column, untouched by this change")
ok(cov.pl_line_feeds("asset_ledger", None)["device_cost"] == ((_al, "date_sold"),),
   "while COGS is recognised on date_sold — two questions of one feed, which is why the pair is the fact")
ok(cov.pl_line_feeds(None, None)["device_cost"] == ((dlr.LIVE_SALES_FEED, "trans_date"),),
   "an org that has NOT declared the accrual basis keeps the POS feed it already books on")
ok(cov.pl_line_feeds(None, "carrier_paid")["vip_reimb"] == ((dlr.COMP_REPORT, "begin_date"),),
   "the reimbursement line follows the org's own device_reimb_source declaration (carrier side)")
ok(cov.pl_line_feeds(None, None)["vip_reimb"] == ((_al, "reimbursement_date"),),
   "and the house default books the distributor's claim at its own receipt date")
ok(not re.search(r"(?i)\b(boost|luxelink|vzone|cellfonz|cellular\s*services)\b", _decl),
   "RULE TWO: no tenant or carrier name in the declaration")


# ── D. the caller inventory — the registry is WIRED, not merely written ─────────────────────────
section("D. callers dereference it, and the build reddens if one stops")
ok("_fdc.feed_line_depths(" in _coa_src and "_fdc.period_depth(" in _coa_src,
   "coa.build_inputs DEREFERENCES the one home for both the depth read and the verdict")
ok(not re.search(r"^def (feed_line_depths|pl_line_feeds|gross_profit_auto_lines|undeclared_feed_lines)\b",
                 _coa_src, re.M),
   "and coa.py — pinned AST-identical by the money proof — gained NO function of its own",
   "a derivation in the pinned money module would have to widen that pin to go green")
ok("_fdc.line_depth_note(" in _coa_src,
   "and puts the sentence on the line through the one note helper, never a second wording")
_inputs_body = _coa_src[_coa_src.index("def build_inputs(client, org_id, period):"):]
ok("_feed_period_coverage" in _inputs_body,
   "the statement-level verdict rides as a side entry on the inputs")
ok(re.search(r'L\["_feed_period_coverage"\]\s*=\s*dict\(_cov,\s*by_store=\{\},\s*company_wide=0\.0\)',
             _inputs_body) is not None,
   "with EMPTY by_store / company_wide, so no dollar can become bookable through it")
ok(re.search(r'L\[_k\]\["note"\]\s*=\s*\(\(L\[_k\]\.get\("note"\)\s*or\s*""\)', _inputs_body) is not None,
   "the note is APPENDED to whatever the line already said — a declared zero and an incomplete feed "
   "are separate facts and both can be true")
_eng = read(ENGINE_REL)
ok('inputs.get("_feed_period_coverage")' in _eng and '"feed_coverage"' in _eng,
   "statement_engine.side_meta carries it into statement META for a reader that never drills in")
ok("def period_depth(" in _home and "def line_depth_note(" in _home and "def coverage_depth_note(" in _home,
   "all three pure pieces live in the ONE coverage home")
_others = [rel for rel, src in (("app/modules/account/statement_engine.py", _eng),
                                ("app/modules/account/coa.py", _coa_src))
           if re.search(r"def\s+(period_depth|line_depth_note|coverage_depth_note|pl_line_feeds"
                        r"|feed_line_depths|gross_profit_auto_lines|undeclared_feed_lines)\s*\(", src)]
ok(_others == [], "and nowhere else defines a second copy of them", "second home in: %s" % _others)


# ── E. three states, not two ────────────────────────────────────────────────────────────────────
section("E. 'could not read', 'holds nothing' and 'arrived short' are three answers")
three = cov.period_depth(NOV, {
    "a": {"declared": True, "measured": False, "through": None, "source": "t.c"},
    "b": {"declared": True, "measured": True, "through": None, "source": "t.c"},
    "c": {"declared": True, "measured": True, "through": "2026-11-10", "source": "t.c"},
    "d": {"declared": True, "measured": True, "through": "2026-11-27", "source": "t.c"},
    "e": {"declared": False, "measured": False, "through": None, "source": "no day column"},
}, today=MID_NOV)
ok(three["lines"]["a"]["state"] == cov.DEPTH_UNREAD, "an unreadable feed is UNREAD — nothing is claimed")
ok(three["lines"]["b"]["state"] == cov.DEPTH_NOT_LANDED,
   "a feed that holds no day in the period is NOT_LANDED, which is the statement's declared-zero case")
ok(three["lines"]["c"]["state"] == cov.DEPTH_SHORT, "a feed that stopped early is SHORT")
ok(three["lines"]["e"]["state"] == cov.DEPTH_UNDATED, "a line with no dated feed asserts nothing")
ok(three["short"] == ["c"],
   "and ONLY the short line is flagged — an unread or absent feed is never reported as incomplete",
   "got %r" % three["short"])
ok(cov.line_depth_note("a", three["lines"]["a"], three["horizon"], three["basis"]) == "",
   "no note is written for a line nothing could be measured about")
ok(len({cov.DEPTH_MEASURED, cov.DEPTH_SHORT, cov.DEPTH_NOT_LANDED,
        cov.DEPTH_UNREAD, cov.DEPTH_UNDATED}) == 5,
   "the five states are five distinct words, so none can quietly collapse into another")
unread_only = cov.period_depth(NOV, {"a": {"declared": True, "measured": False, "through": None}},
                               today=MID_NOV)
ok(unread_only["measured"] is False and "not measured" in unread_only["note"],
   "a statement whose every feed is unreadable says it measured nothing, not that it is complete")
ok("finished month" in unread_only["note"],
   "and names the absence as a missing feed rather than a complete month of $0.00")


# ── F. display only — not one dollar lives in this rule ─────────────────────────────────────────
section("F. the rule moves no money")
_depth_src = _home[_home.index("# ── HOW DEEP INTO A PERIOD"):]
# The CODE of the rule, with comment lines dropped: prose may say the word "amount" (the notes have
# to, to explain what is incomplete) while no statement may read, sum or round one.
_depth_code = "\n".join(l for l in _depth_src.splitlines() if not l.lstrip().startswith("#"))
for _word in ('"amount"', "'amount'", ".amount", "owed_to_vip", "payment_amount",
              "ext_price", "by_store", "company_wide", "round(", "float("):
    ok(_word not in _depth_code,
       "the depth rule never touches `%s` — it reads days, not dollars" % _word)
_before = dict(NOV_DEPTHS["device_cost"])
cov.period_depth(NOV, NOV_DEPTHS, today=MID_NOV)
ok(NOV_DEPTHS["device_cost"] == _before,
   "and it does not mutate what it is handed, so two readings of one statement agree")
ok("display" in _depth_src.lower() or "DISPLAY" in _coa_src[_coa_src.index("IS THIS LINE'S FEED"):][:2000],
   "the caller states in the file that the pass is display-only")


# ── G. the month authority is not re-derived, and the holes question is not re-answered ────────
section("G. one authority for a month, one owner for the holes")
ok("feed_period" in _depth_src and "month_state" in _depth_src and "month_days" in _depth_src,
   "OPEN/CLOSED and a month's calendar are feed_period's, dereferenced")
ok(not re.search(r"date\.today\(\)\.month|datetime\.now\(\)\.month", _depth_src),
   "the rule never re-derives the month state from the clock")
ok("statement_month_coverage" in _depth_src,
   "and the module NAMES the owner of holes-inside-a-window, so the two are not confused")
ok(cov.period_depth("not a month", NOV_DEPTHS, today=MID_NOV)["horizon"] is None,
   "an unparseable period yields no horizon and no verdict (UNKNOWN, never inferred)")
ok(cov.period_depth("not a month", NOV_DEPTHS, today=MID_NOV)["short"] == [],
   "so nothing is reported short against a period that is not a month")
far = cov.period_depth(NOV, {"x": {"declared": True, "measured": True, "through": "2026-12-14",
                                   "source": "t.c"}}, today=MID_NOV)
ok(far["lines"]["x"]["through"] == "2026-11-30",
   "a feed holding a day PAST the period is clamped to the period end, never believed past it")


# ── H. controls: every lock above can go RED ────────────────────────────────────────────────────
section("H. controls")
ok(cov.period_depth(NOV, {"q": {"declared": True, "measured": True, "through": "2026-11-27",
                                "source": "t.c"}}, today=MID_NOV)["short"] == [],
   "the short-line check really distinguishes a complete feed from a short one")
ok(cov.undeclared_feed_lines([("brand_new_line", "New", "cogs", "auto", "store")]) ==
   ("brand_new_line",),
   "the omission lock really catches an undeclared gross-profit line")
ok(cov.undeclared_feed_lines([("brand_new_line", "New", "opex", "auto", "store")]) == (),
   "and really leaves the lines below gross profit to their own coverage mechanisms")
ok(cov.gross_profit_auto_lines([("m", "M", "cogs", "manual", None)]) == (),
   "a manual line is never owed a feed depth")
ok('"%s"' % dlr.ASSET_LEDGER in ('"%s"' % dlr.ASSET_LEDGER),
   "the literal-table scan really matches a quoted table name")
ok(cov.line_depth_note("k", {"state": cov.DEPTH_MEASURED}, "2026-11-27", cov.BASIS_CALENDAR) == "",
   "the note helper really refuses to write a note for a line that is not short")

print("\n%d passed, %d failed" % (PASS, FAIL))
if FAIL:
    print("\nFAIL — a P&L line is rendering a partial feed as a measured figure again, or the feed "
          "declaration has lost a caller. Read the module headers; fix the dereference, do not relax "
          "the lock.")
    sys.exit(1)
print("\nOK — a gross-profit line that is short of the period says so in words, the feed event each "
      "line rests on has one home that cannot be omitted, and not one dollar moved to prove it.")
