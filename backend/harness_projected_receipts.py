#!/usr/bin/env python3
"""§PAYABLES-04 LOCK — a projected receipt rests on a DECLARATION and never on an assumption.

WHY A LOCK AND NOT JUST TESTS. Every figure this feature prints is about money that has not arrived
yet, so there is nothing to tie it out against. The only thing standing between the owner and a
confident, invented cash forecast is that four facts must each be DECLARED before anything is drawn —
and the easiest way to break that is not a wrong calculation, it is a default. One `value or 0.75`,
one `day = day or 15`, one `duration_months or 6` and the report starts answering a question nobody
asked it, in a number that looks exactly like the real thing. Tests prove today's behaviour; this
fails the BUILD when tomorrow's quietly acquires a default.

The sections, each with an ARMED negative control so none can pass vacuously:

  §A  the rung convention is DEREFERENCED from `commission_legs`, never re-derived — and the two
      directions are proved mutual inverses, which is the only thing making the forward one safe;
  §B  no default stands behind any declared fact: no `or <literal>` on a rate, a day or a rung, and
      `ladder_is_declared` is the single test every caller asks;
  §C  the pure module stays pure — no clock, no DB handle, no carrier/tenant/product name;
  §D  an undeclared ladder yields None and a SENTENCE, never 0.00;
  §E  a rung already past is held back, so one dollar cannot land on the calendar twice;
  §F  the MRC basis conversion has one home, and a net basis with nothing declared refuses;
  §G  the forecast never folds into the measured netting — `cash_calendar.build`'s arithmetic is
      untouched and the combined net needs both halves;
  §H  the paged reads go through the §CORE-05 one home, which is how the live defect this change
      found became impossible rather than fixed.

DB-FREE and import-free of any framework.
"""
import ast
import inspect
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from app.modules.commcalc import commission_legs as legs            # noqa: E402
from app.modules.commcalc import data_lineage_registry as lineage   # noqa: E402
from app.modules.payables import cash_calendar as cal               # noqa: E402
from app.modules.payables import projected_receipts as pr           # noqa: E402

FAILED = []
PASSED = 0


def check(label, ok):
    global PASSED
    if ok:
        PASSED += 1
        print("PASS  %s" % label)
    else:
        FAILED.append(label)
        print("FAIL  %s" % label)


def src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def code_only(text):
    """Source with docstrings and comments stripped, so a LOCK reads CODE and not prose.

    DOCSTRINGS THROUGH THE AST, COMMENTS BY REGEX AFTERWARDS. A docstring naming a rate or a day is
    exactly what these sections search for, and this module's docstrings are full of both — strip
    them the wrong way and every check below passes over an empty string.
    """
    tree = ast.parse(text)
    drop = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                for ln in range(body[0].lineno, (body[0].end_lineno or body[0].lineno) + 1):
                    drop.add(ln)
    kept = [("" if (i + 1) in drop else ln)
            for i, ln in enumerate(text.splitlines())]
    return "\n".join(re.sub(r"#.*$", "", ln) for ln in kept)


PR_SRC = src(os.path.join("app", "modules", "payables", "projected_receipts.py"))
PR_CODE = code_only(PR_SRC)
ROUTER_CODE = code_only(src(os.path.join("app", "modules", "payables", "router.py")))
CAL_CODE = code_only(src(os.path.join("app", "modules", "payables", "cash_calendar.py")))
RECEIPTS_CODE = code_only(src(os.path.join("app", "modules", "payables", "expected_receipts.py")))
OWED_CODE = code_only(src(os.path.join("app", "modules", "payables", "owed_read.py")))
#: THE ACTIVATION READ MOVED on 2026-12-22 (§COMMCALC-140): the cohort view on the Commission
#: Received report needs the same activations this projection does, so the read lives in the one home
#: for master-agent store reads and the payables router DEREFERENCES it. This lock follows the read
#: to where it is rather than asserting about the file it used to sit in — a check that silently stops
#: covering the code it was written for is worse than no check.
ACTIVATION_CODE = code_only(src(os.path.join("app", "modules", "commcalc", "ma_store_money.py")))
#: AND THE LADDER READ MOVED with it, to the module that owns the declaration: the cohort view reads
#: the same declared ladders this projection does (§COMMCALC-140), and the shaping of a stored row
#: into a ladder is one fact with one home. Same reason as above — the lock follows the code.
DECLARATION_CODE = code_only(src(os.path.join("app", "modules", "commcalc",
                                              "carrier_expected_comp.py")))
#: The migration is read as TEXT, not stripped as code: its constraints are the second place the same
#: impossibility is refused, and a reader that could not see them could not prove that.
MIG = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "database", "migrations",
                        "1174_projected_receipt_schedule.sql")).read()

print("§A  THE RUNG CONVENTION IS ONE FACT ASKED FROM TWO DIRECTIONS")
print("-" * 98)

check("A1 the inverse lives in `commission_legs` beside the forward direction, not in the projector",
      callable(getattr(legs, "period_of_leg", None))
      and callable(getattr(legs, "leg_month_from_dates", None)))

_roundtrip = all(
    legs.leg_month_from_dates(legs.period_of_leg(act, n), act) == n
    for act in ("2026-01-31", "2026-02-28", "2026-06-05", "2026-11-14", "2026-12-31")
    for n in range(1, 13))
check("A2 the two directions are MUTUAL INVERSES over every rung of five activation dates — the "
      "forward projection is only as safe as this equality", _roundtrip)

check("A3 rung 1 is the activation month ITSELF, so the offset is n-1 and never n (one rung of "
      "drift is a whole month of money on the wrong side of a date range)",
      legs.period_of_leg("2026-11-14", 1) == "2026-11"
      and legs.period_of_leg("2026-11-14", 2) == "2026-12")

check("A4 the projector DEREFERENCES it and computes no month of its own: no month arithmetic on "
      "an activation date anywhere in its code",
      "period_of_leg" in PR_CODE
      and not re.search(r"month\s*\+\s*\(?\s*(leg|n|rung)", PR_CODE)
      and not re.search(r"\*\s*12\s*\+", PR_CODE.replace("period_of_leg", "")))

check("A5 ARMED: the round-trip really goes red for a convention that is off by one",
      legs.leg_month_from_dates(legs.period_of_leg("2026-11-14", 3), "2026-11-14") != 4)

print("\n§B  NO DEFAULT STANDS BEHIND A DECLARED FACT")
print("-" * 98)

#: The numbers a default would most plausibly be written as — one tenant's contract, which is exactly
#: what RULE TWO forbids in code. Derived nowhere: these are the figures in this repository's own
#: notes, so a copy-paste of them into the projector is what this check is looking for.
TEMPTING = ("0.75", "0.915", "0.5066", "15", "13", "6", "31")
_defaults = re.findall(r"\bor\s+(" + "|".join(re.escape(t) for t in TEMPTING) + r")\b", PR_CODE)
check("B1 no `or <literal>` completes a rate, a gross-up, a day or a rung in the projector — a "
      "default that is really one company's contract is the per-tenant code RULE TWO forbids. "
      "Found: %s" % (", ".join(sorted(set(_defaults))) or "none"),
      not _defaults)

_sig = inspect.signature(pr.project)
check("B2 `project` takes its ladder as a REQUIRED keyword with no default behind it",
      "ladder" in _sig.parameters
      and _sig.parameters["ladder"].default is inspect.Parameter.empty)

for fn, args in (("rung_date", ("activation_date", "leg_month")),
                 ("rung_amount", ("mrc",)),
                 ("list_mrc", ("raw",))):
    s = inspect.signature(getattr(pr, fn))
    kwonly = [p for p in s.parameters.values()
              if p.kind is inspect.Parameter.KEYWORD_ONLY and p.default is inspect.Parameter.empty]
    check("B3 `%s` makes the declared fact a REQUIRED keyword (%s), so a caller that has not asked "
          "the company cannot answer for it" % (fn, ", ".join(p.name for p in kwonly) or "none"),
          bool(kwonly))

check("B4 `ladder_is_declared` is the ONE test of 'declared enough' and every entry point asks it — "
      "three opinions of that would be three different thresholds for printing money",
      callable(pr.ladder_is_declared)
      and PR_CODE.count("ladder_is_declared(") >= 2
      and "ladder_is_declared" in DECLARATION_CODE
      and "def ladders_from_rows" not in ROUTER_CODE)

_lad = {"first_rung": 2, "last_rung": 6, "rate_type": "pct_mrc", "value": 0.75,
        "day_convention": pr.DAY_ANNIVERSARY, "fixed_day": None}
check("B5 every one of the five required fields really gates it, one at a time",
      pr.ladder_is_declared(_lad)
      and all(not pr.ladder_is_declared(dict(_lad, **{f: None})) for f in pr.LADDER_FIELDS))

check("B6 a convention or rate type nobody declared is REFUSED rather than read as the nearest one",
      not pr.ladder_is_declared(dict(_lad, day_convention="whenever"))
      and not pr.ladder_is_declared(dict(_lad, rate_type="vibes"))
      and pr.rung_date("2026-11-14", 2, convention="whenever") is None
      and pr.rung_amount(40.0, rate_type="vibes", value=1) is None)

check("B7 ARMED: the default detector really sees one",
      bool(re.findall(r"\bor\s+(0\.75)\b", "value = row.get('value') or 0.75")))

print("\n§C  THE PURE MODULE STAYS PURE")
print("-" * 98)

check("C1 no clock of its own — a module that read the system clock would answer differently on two "
      "days from the same inputs and no test could pin it (`as_of` is an argument)",
      not any(w in PR_CODE for w in ("date.today(", "datetime.now(", "utcnow(", "time.time(")))

check("C2 no database handle and no framework: it is handed rows and returns answers",
      not any(w in PR_CODE for w in ("get_supabase", "client.schema", "APIRouter", "HTTPException")))

check("C3 RULE TWO — no carrier, tenant or product name anywhere in it, prose included",
      not any(w in PR_SRC.lower() for w in
              ("total wireless", "vidapay", "boost", "luxelink", "vzone", "verizon", "xfinity")))

check("C4 the three day conventions are named ONCE and the tuple has no strangers, so a surface "
      "offering a fourth cannot exist",
      set(pr.DAY_CONVENTIONS) == {pr.DAY_ANNIVERSARY, pr.DAY_MONTH_END, pr.DAY_FIXED}
      and all(pr.rung_date("2026-11-14", 2, convention=c, fixed_day=15) for c in pr.DAY_CONVENTIONS))

check("C5 ARMED: the purity scan can see a clock",
      "date.today(" in code_only("def f():\n    return date.today()\n"))

print("\n§D  AN UNDECLARED LADDER IS A SENTENCE, NEVER A ZERO")
print("-" * 98)

_acts = [{"date": "2026-11-14", "mrc": 40.0, "count": 1}]
_none = pr.project(_acts, ladder=None, start="2026-12-01", end="2027-06-30")
check("D1 nothing declared -> `total` is None and NOT 0.00: zero is a plausible-looking answer about "
      "money and the one this whole feature exists to avoid giving",
      _none["declared"] is False and _none["total"] is None and _none["rows"] == [])

check("D2 ...and it says what to declare, in words a reader can act on",
      bool(_none["note"]) and _none["note"] == pr.NOT_DECLARED_NOTE
      and "declare" in pr.NOT_DECLARED_NOTE.lower())

check("D3 a partial ladder is NO ladder — absence is never a declaration (§STOREOPS-22)",
      all(pr.project(_acts, ladder=dict(_lad, **{f: None}),
                     start="2026-12-01", end="2027-06-30")["total"] is None
          for f in pr.LADDER_FIELDS))

check("D4 a line nobody can PRICE is counted apart, not zeroed — 'this line earns nothing' is a "
      "different and false claim from 'we do not hold its plan price'",
      pr.rung_amount(None, rate_type="pct_mrc", value=0.75) is None
      and pr.project([{"date": "2026-11-14", "mrc": None, "count": 1}],
                     ladder=_lad, start="2026-01-01", end="2027-12-31")["unpriced_rows"] == 1)

check("D5 the caveats are the SERVER's words, so a page cannot word them a second way and drift",
      all(getattr(pr, n) for n in ("SPREAD_NOTE", "CEILING_NOTE", "ALREADY_DUE_NOTE"))
      and "month" in pr.SPREAD_NOTE.lower())

check("D6 ARMED: a complete ladder really does answer, so D1-D3 are not passing on a broken module",
      pr.project(_acts, ladder=_lad, start="2026-01-01", end="2027-12-31")["total"] == 150.0)

print("\n§E  A RUNG ALREADY PAST IS NOT PROJECTED AGAIN")
print("-" * 98)

_past = pr.project([{"date": "2026-06-14", "mrc": 40.0, "count": 1}],
                   ladder=_lad, start="2026-01-01", end="2027-12-31", as_of="2026-09-30")
check("E1 rungs at or before the as-of date are HELD BACK: the measured side already carries what "
      "landed, and projecting it too puts one dollar on the calendar twice",
      [r["rung"] for r in _past["rows"]] == [5, 6])

check("E2 ...and they are COUNTED, never silently dropped — a rung that fell due and was never paid "
      "is itself the finding",
      _past["already_due_rows"] == 3 and _past["already_due_amount"] == 90.0)

check("E3 money outside the window is reported apart so a reader widens the dates rather than "
      "concluding it does not exist",
      pr.project([{"date": "2026-11-14", "mrc": 40.0, "count": 1}], ladder=_lad,
                 start="2026-12-01", end="2027-01-31")["out_of_span_rows"] == 3)

check("E4 the total is the SUM OF THE ROWS and not a second arithmetic over the same inputs — a "
      "figure with no set of rows adding up to it cannot be tied out (§CORE-17.3h)",
      all(got["total"] == round(sum(r["amount"] for r in got["rows"]), 2)
          for got in (_past, pr.project(_acts, ladder=_lad, start="2026-01-01", end="2027-12-31"))))

check("E5 ARMED: without an as-of nothing is held back, so E1 is measuring the cut and not an "
      "empty projection",
      pr.project([{"date": "2026-06-14", "mrc": 40.0, "count": 1}], ladder=_lad,
                 start="2026-01-01", end="2027-12-31")["already_due_rows"] == 0)

print("\n§F  THE MRC BASIS HAS ONE HOME AND A NET BASIS REFUSES WITHOUT A DECLARATION")
print("-" * 98)

check("F1 which column states a line's monthly price, and on what basis, is declared in the LINEAGE "
      "REGISTRY beside the other column facts — spelling it in a report is the §PAYABLES-03 defect",
      lineage.mrc_column(lineage.MA_COMMISSION) == ("mrc_net_discount", lineage.MRC_BASIS_NET)
      and lineage.declares_mrc_column(lineage.MA_COMMISSION)
      and not lineage.declares_mrc_column(lineage.MA_DAILY_TX))

check("F2 every feed the registry knows has an ANSWER, including None — an omission must not read "
      "as 'this feed states no price'. Missing: %s"
      % (", ".join(t for t in lineage.DATA_DATE_COLUMN_BY_TABLE
                   if lineage.DATA_DATE_COLUMN_BY_TABLE[t]
                   and t not in lineage.MRC_COLUMN_BY_TABLE) or "none"),
      not [t for t in lineage.DATA_DATE_COLUMN_BY_TABLE
           if lineage.DATA_DATE_COLUMN_BY_TABLE[t] and t not in lineage.MRC_COLUMN_BY_TABLE])

check("F3 the conversion is ONE named function, and a NET basis with nothing declared refuses — "
      "applying a list rate to a netted figure is wrong by exactly the carrier's own cut, in silence",
      pr.list_mrc(36.60, basis=lineage.MRC_BASIS_NET, gross_up=0.915) == 40.0
      and pr.list_mrc(36.60, basis=lineage.MRC_BASIS_NET) is None
      and pr.list_mrc(40.0, basis=lineage.MRC_BASIS_LIST) == 40.0)

check("F4 a LIST basis ignores a gross-up nobody needs, so a conversion cannot be applied twice",
      pr.list_mrc(40.0, basis=lineage.MRC_BASIS_LIST, gross_up=0.915) == 40.0)

check("F5 the divisor is nowhere in the projector's own code — it is the tenant's contract and "
      "arrives as an argument",
      "0.915" not in PR_CODE and ".915" not in PR_CODE)

check("F6 ARMED: a net basis with a nonsense share refuses rather than dividing by it",
      all(pr.list_mrc(36.60, basis=lineage.MRC_BASIS_NET, gross_up=g) is None
          for g in (0, -1, 1.5, "x", None)))

print("\n§G  THE FORECAST NEVER FOLDS INTO THE MEASURED NETTING")
print("-" * 98)

check("G1 `cash_calendar.build` — the proven netting — knows nothing about a projection: a forecast "
      "and a fact adding up to one number is a figure nobody can tie out",
      "projected" not in CAL_CODE and "projected" not in inspect.signature(cal.build).parameters)

check("G2 the router adds it BESIDE the day rows rather than inside them, and the combined net is "
      "a THIRD field, so a reader can see which of the two they are acting on",
      "net_with_projected" in ROUTER_CODE and "projected_in" in ROUTER_CODE)

check("G3 the combined net is withheld unless BOTH halves exist — a forecast plus an unknown is not "
      "a cash position",
      re.search(r"net_with_projected.*\n(.*\n){0,6}.*proj_total is not None", ROUTER_CODE)
      is not None)

check("G4 `by_day` folds the projection's OWN rows and never recomputes from the activations, so "
      "the grid and the total cannot disagree",
      "rows" in code_only(inspect.getsource(pr.by_day))
      and "activations" not in code_only(inspect.getsource(pr.by_day)))

check("G5 ARMED: the build-signature check can see a parameter that is there",
      "expected_rows" in inspect.signature(cal.build).parameters)

print("\n§I  A LAG IS COUNTED FROM AN EVENT, AND BOTH LAGS ARE DECLARED")
print("-" * 98)
# OWNER RULING 2026-12-19: *"we are not decalring a fixed day as the first commission comes within
# 10-3 days of the date a line is activated and the second month is paid when after the customer pays
# the second bill and there on."* Rung 1 waits on the ACTIVATION; every later rung waits on a
# SUBSCRIBER PAYING A BILL. Two different events, so two declared lags, and the day the projection
# prints is the billing day PLUS the lag.

check("I1 which lag applies to a rung has ONE home, so no caller chooses for itself",
      callable(getattr(pr, "lag_for_rung", None)))

_lad = {"first_rung": 1, "last_rung": 3, "rate_type": pr.RATE_FLAT, "value": 10.0,
        "day_convention": pr.DAY_ANNIVERSARY,
        pr.FIRST_RUNG_LAG: 10, pr.LATER_RUNG_LAG: 7}
check("I2 rung 1 takes the activation lag and every later rung the bill-payment lag",
      pr.lag_for_rung(_lad, 1) == 10.0
      and all(pr.lag_for_rung(_lad, n) == 7.0 for n in (2, 3, 6, 12)))

check("I3 NO DEFAULT stands behind either lag — a module-level number would be this platform "
      "inventing a term of somebody's carrier contract",
      not re.search(r"(FIRST_RUNG_LAG|LATER_RUNG_LAG|lag_days)\s*(=|,)\s*\d", PR_CODE)
      and not re.search(r"lag_days\s*or\s*\d", PR_CODE)
      and not re.search(r"\.get\(\s*(FIRST_RUNG_LAG|LATER_RUNG_LAG)[^)]*,\s*\d", PR_CODE))

check("I4 an undeclared lag is a SENTENCE, not a silent zero — the two states cannot be confused",
      pr.rung_date("2026-11-15", 1, convention=pr.DAY_ANNIVERSARY, lag_days=None) == "2026-11-15"
      and pr.rung_date("2026-11-15", 1, convention=pr.DAY_ANNIVERSARY, lag_days=0) == "2026-11-15"
      and pr.project([{"date": "2026-11-15", "mrc": 40.0, "count": 1}],
                     ladder={k: v for k, v in _lad.items()
                             if k not in (pr.FIRST_RUNG_LAG, pr.LATER_RUNG_LAG)},
                     start="2026-11-01", end="2027-06-30")["lag_note"] == pr.LAG_NOT_DECLARED_NOTE)

check("I5 a declared lag silences the notice rather than nagging on every answer",
      pr.project([{"date": "2026-11-15", "mrc": 40.0, "count": 1}],
                 ladder=_lad, start="2026-11-01", end="2027-06-30")["lag_note"] is None)

check("I6 THE LAG CROSSES INTO THE NEXT MONTH AND IS NOT CLAMPED BACK — a line activated on the "
      "28th is billed on the 28th and paid in the following month, and clamping would put the "
      "money on a day it has never been paid on",
      pr.rung_date("2026-11-28", 1, convention=pr.DAY_ANNIVERSARY, lag_days=7) == "2026-12-05"
      and pr.rung_date("2026-12-28", 1, convention=pr.DAY_ANNIVERSARY, lag_days=10) == "2027-01-07")

check("I7 ...while the rung still BELONGS to its own period: the lag moves the cash, never the rung",
      legs.period_of_leg("2026-11-28", 2) == "2026-12"
      and pr.rung_date("2026-11-28", 2, convention=pr.DAY_ANNIVERSARY, lag_days=7) == "2027-01-04")

check("I8 a negative lag is refused rather than dating a rung BEFORE the event it waits on",
      pr.rung_date("2026-11-15", 1, convention=pr.DAY_ANNIVERSARY, lag_days=-1) is None)

check("I9 the migration refuses a negative lag too, so a stored impossibility cannot outlive "
      "whoever typed it",
      "first_rung_lag_days is null or first_rung_lag_days between 0 and 365" in MIG
      and "later_rung_lag_days is null or later_rung_lag_days between 0 and 365" in MIG)

check("I10 the reader asks the DECLARED columns by name, so a lag typed on the screen reaches the "
      "projection without a second edit",
      "first_rung_lag_days" in DECLARATION_CODE
      and "later_rung_lag_days" in DECLARATION_CODE
      and "_proj.FIRST_RUNG_LAG" in DECLARATION_CODE
      and "_proj.LATER_RUNG_LAG" in DECLARATION_CODE)

check("I11 the bill-payment mechanism travels ON the answer, declared or not — the reason a "
      "trailing total is a ceiling is that a rung waits on a stranger paying a bill",
      pr.project([], ladder={}, start="2026-11-01", end="2027-06-30").get("bill_paid_note")
      == pr.BILL_PAID_NOTE
      and pr.project([{"date": "2026-11-15", "mrc": 40.0, "count": 1}], ladder=_lad,
                     start="2026-11-01", end="2027-06-30").get("bill_paid_note")
      == pr.BILL_PAID_NOTE)

check("I12 ARMED: the no-default scan really sees a planted lag default",
      bool(re.search(r"lag_days\s*or\s*\d", code_only("x = lag_days or 7\n"))))

check("I13 ARMED: and a planted keyword default on the reader",
      bool(re.search(r"(FIRST_RUNG_LAG|LATER_RUNG_LAG|lag_days)\s*(=|,)\s*\d",
                     code_only("def f(*, lag_days=7):\n    return lag_days\n"))))

print("\n§H  EVERY PAGED READ GOES THROUGH THE §CORE-05 ONE HOME")
print("-" * 98)

#: THE LIVE DEFECT THIS CHANGE FOUND. The inbound read paged `.order(payment_date).range(...)` — an
#: order that is only PARTIAL, because a payment date is not unique. Three successive reads of the
#: house org's December 2026 window returned $291,655.15, $312,712.39 and $341,146.07 from a table
#: nothing was writing to. The §CORE-05 one home exists precisely for this and two payables reads had
#: not been wired to it; the third was written by hand an hour later with the same bug.
check("H1 the inbound read, the processor-fed owed read and the activation read all page through "
      "`core/feed_read.read_all` — the mistake is not hard to make, it is hard to NOT make",
      all("read_all(" in c for c in (RECEIPTS_CODE, OWED_CODE, ACTIVATION_CODE)))

check("H2 ...and none of them cuts its own pages any more: no `.range(` survives in the two reads "
      "this change repaired",
      ".range(" not in RECEIPTS_CODE
      and ".range(" not in OWED_CODE.split("def dated_owed")[0])

check("H3 the key the pages are cut on is the one home's, asked rather than spelled",
      "with_key(" in RECEIPTS_CODE and "with_key(" in OWED_CODE
      and "with_key(" in ACTIVATION_CODE)

check("H3b the payables router holds no activation read of its own any more — it dereferences the "
      "one home, so there is no second read to drift",
      "read_activations(" in ROUTER_CODE and "def read_activations" not in ROUTER_CODE)

check("H4 ARMED: the scan really sees a hand-cut page loop",
      ".range(" in code_only("def f(q):\n    return q.order('d').range(0, 999)\n"))

print("\n" + "=" * 98)
if FAILED:
    print("RED — %d check(s) failed:" % len(FAILED))
    for f in FAILED:
        print("  · %s" % f)
    sys.exit(1)
print("%d/%d checks passed" % (PASSED, PASSED))
print("A projected receipt is four declarations and a dereferenced convention, or it is not a "
      "figure at all.")
