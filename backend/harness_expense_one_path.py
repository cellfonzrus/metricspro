"""DB-FREE PROOF — one question, one path: the expense and statement reads that disagreed.

OWNER, 2026-10-06: *"make sure all expenses and every commission and residual is assigned properly
and p&l calculated properly then the data for all reports should be aligned"*. Three mechanisms were
answering a question a second time, or reporting an absence as a result. All three are unfixed
SIBLINGS of design fixes this house has already shipped — which is exactly the failure the
"find the siblings before you ship" rule exists to catch.

THE THREE DEFECTS, measured live on the house and LuxeLink orgs.

1. A GATED DETECTOR REPORTED A CLEAN ZERO (sibling of §19.49, the absence-as-a-result class).
   `labour_coverage.commission_collisions` can only run on the org's OWN
   `account_config.labour_commission_expense_names` (RULE TWO — no expense name is spelled in
   code). With that list empty it returned `total_double_booked: 0.0` and `note: None`, which reads
   exactly like "measured, and nothing is double-booked". The house org IS that org, and the live
   overlap by the detector's own formula is $2,707.88 July / $7,176.71 August / $9,975.64 September
   — $19,860.23 of labour in the P&L twice while the platform reported $0.00. `suppression_plan`
   right below it had always drawn this line with its `active` flag; the detector had not.

2. A PERIOD FILTER MATCHED ONE SPELLING (sibling of §19.47, the one-stored-spelling class).
   `statement_filter.filtered_statement` read `.eq("period", period)` for both its per-store fetch
   and its line-skeleton fetch, while `router._read` already dereferenced `_period.period_keys`. So
   `GET /account/pl/<month>?stores=<any>` returned `computed: true` with an EMPTY statement and
   `net_income 0.00` for a month stored under the other spelling — a filter that reads as "this
   subset earned nothing" rather than "not computed". Latent rather than on-screen (the browser
   always sends the month-name form), but any API, notify or scheduled caller holding the ISO form
   got the $0.00. Widening the filter ALONE would have been worse than the defect: a month stored
   under BOTH spellings would contribute every store twice and the filtered figures would DOUBLE.

3. A THIRD PATH FOR "WHAT DID THIS STORE SPEND THAT MONTH?" (sibling of §6623's one home).
   `GET /commcalc/expenses-trend` read `store_expenses` raw — no carry-forward and no store
   resolution — while the P&L (`account/coa.build_inputs`) and the GP report (`_compute_gp`) both go
   through `expenses_effective.effective_expense_rows`. Live: the house P&L booked $379,108.81 of
   CARRIED October store opex and the trend had no October row at all; LuxeLink's September and
   October both booked $275,610.15 in the P&L and neither appeared in the trend.

WHAT THIS HARNESS LOCKS:
  §A the gated detector's tri-state verdict, and the retired clean-zero reproduced
  §B `effective_series` — the carry-forward rule over a whole axis of months
  §C THE EQUIVALENCE PROOF: the series and the single-period reader agree, month for month
  §D the filtered statement reads every spelling AND dedupes, so widening cannot double
  §E the un-wiring locks — no caller may go back to a second path or a defaulted verdict
  §F RULE TWO and purity

Run:  cd backend && python3 harness_expense_one_path.py
"""
import ast
import re
import os
import sys
from app.core.source_segment import source_segment  # noqa: E402

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

from app.modules.commcalc import expenses_effective as EX
from app.modules.commcalc import labour_coverage as LC

EXPFX = "app/modules/commcalc/expenses_effective.py"
LCOV = "app/modules/commcalc/labour_coverage.py"
SFILT = "app/modules/account/statement_filter.py"
ANALYSIS = "app/modules/account/analysis.py"
ROUTER = "app/modules/commcalc/router.py"

PASS, FAIL = 0, 0


def ok(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


def eq(name, got, want):
    ok(name, got == want, f"\n     got:  {got!r}\n     want: {want!r}")


def _src(rel):
    return open(os.path.join(_HERE, rel)).read()


def _code_only(src):
    """Source with comments and docstrings stripped, so a lock tests CODE not prose."""
    out = [ln.split("  #")[0] for ln in src.splitlines() if not ln.strip().startswith("#")]
    txt = "\n".join(out)
    try:
        tree = ast.parse(txt)
    except SyntaxError:
        return txt
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            d = ast.get_docstring(node, clean=False)
            if d:
                txt = txt.replace(d, "")
    return txt


def _fn_src(rel, name):
    """The CODE of one function, comments and docstring stripped."""
    txt = _code_only(_src(rel))
    tree = ast.parse(txt)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return source_segment(txt, node) or ""
    return ""


def exp(code, name, amount, period, source_key=None):
    return {"store_code": code, "expense_name": name, "amount": amount,
            "period": period, "source_key": source_key}


# ══════════════════════════════════════════════════════════════════════════════════════════════
print("\n§A A GATED DETECTOR SAYS SO — the clean zero that was never a measurement")
# ══════════════════════════════════════════════════════════════════════════════════════════════
AUG = [exp("B-1", "Employee Commission", 500.0, "August 2026"),
       exp("B-2", "Employee Commission", 500.0, "August 2026")]
REP = {"B-1": 821.65, "B-2": 300.0}

_retired = lambda: {"names": [], "stores": [], "total_double_booked": 0.0,   # noqa: E731
                    "note": None}
_was = _retired()
ok("A1 the retired shape reported a total of 0.0 for an org that never measured",
   _was["total_double_booked"] == 0.0 and _was["note"] is None)
ok("A2 …which is arithmetically indistinguishable from a real finding of nothing",
   _was["total_double_booked"] == LC.commission_collisions([], {}, ["employee commission"]
                                                           )["total_double_booked"])
_un = LC.commission_collisions(AUG, REP, None)
eq("A3 unconfigured now returns the not-configured verdict", _un.get("verdict"),
   getattr(LC, "VERDICT_NOT_CONFIGURED", "not_configured"))
eq("A4 …and `measured` is False", _un.get("measured"), False)
eq("A5 …and the total is None, so an absence can never be summed or charted",
   _un.get("total_double_booked"), None)
ok("A6 …and None is not 0.0 — the defect's own shape cannot come back",
   _un.get("total_double_booked") is None and _un.get("total_double_booked") != 0.0)
ok("A7 …and the note tells a reader it was NOT checked",
   "NOT CHECKED" in (_un.get("note") or ""))
for empty in ([], (), None, set(), ["", "  "]):
    _e = LC.commission_collisions(AUG, REP, empty)
    ok(f"A8 every empty vocabulary shape is not_configured ({empty!r})",
       _e.get("verdict") == getattr(LC, "VERDICT_NOT_CONFIGURED", "not_configured")
       and _e.get("total_double_booked") is None)
_con = LC.commission_collisions(AUG, REP, ["employee commission"])
eq("A9 a CONFIGURED org is measured", _con.get("verdict"), getattr(LC, "VERDICT_MEASURED", "measured"))
eq("A10 …with a real total", _con.get("measured"), True)
ok("A11 …and the measured total is a number, never None",
   isinstance(_con.get("total_double_booked"), float))
ok("A12 a configured org that really has no overlap reports 0.0 AND measured=True",
   (lambda r: r.get("total_double_booked") == 0.0 and r.get("measured") is True)(
       LC.commission_collisions(AUG, {}, ["employee commission"])))
eq("A13 the two verdict strings are the ONE vocabulary",
   sorted({getattr(LC, "VERDICT_MEASURED", None), getattr(LC, "VERDICT_NOT_CONFIGURED", None)},
          key=str), ["measured", "not_configured"])
ok("A14 the sibling `suppression_plan` already said so with `active` — still does",
   LC.suppression_plan(AUG, REP, None)["active"] is False)

# ══════════════════════════════════════════════════════════════════════════════════════════════
print("\n§B effective_series — THE carry-forward rule over a whole axis of months")
# ══════════════════════════════════════════════════════════════════════════════════════════════
ROWS = [exp("B-1", "Rent", 100.0, "July 2026"),
        exp("B-2", "Rent", 200.0, "July 2026"),
        exp("B-1", "PTO accrual", 50.0, "July 2026", source_key="payroll_gross"),
        exp("B-1", "Rent", 110.0, "August 2026")]
S = EX.effective_series(ROWS, ["July 2026", "August 2026", "September 2026", "October 2026"])
eq("B1 a month with its OWN rows uses them verbatim, system rows included",
   sorted(r["amount"] for r in S["July 2026"]["rows"]), [50.0, 100.0, 200.0])
eq("B2 …and is not marked carried", S["July 2026"]["carried_from"], None)
eq("B3 a month with its own rows is untouched even when a prior month is richer",
   [r["amount"] for r in S["August 2026"]["rows"]], [110.0])
eq("B4 an empty month carries the latest STRICTLY-PRIOR month", S["September 2026"]["carried_from"],
   "August 2026")
eq("B5 …and carries only that month's MANUAL rows", [r["amount"] for r in
   S["September 2026"]["rows"]], [110.0])
eq("B6 a second empty month carries from the same latest real month, not from the carried one",
   (S["October 2026"]["carried_from"], [r["amount"] for r in S["October 2026"]["rows"]]),
   ("August 2026", [110.0]))
_sys = EX.effective_series([exp("B-1", "PTO accrual", 9.0, "July 2026", source_key="payroll_gross")],
                           ["August 2026"])
eq("B7 a SYSTEM row is never carried into another month (it would double-book)",
   (_sys["August 2026"]["rows"], _sys["August 2026"]["carried_from"]), ([], "July 2026"))
_both = EX.effective_series([exp("B-1", "Rent", 7.0, "2026-07")], ["July 2026"])
eq("B8 both spellings of a month occupy ONE slot", [r["amount"] for r in _both["July 2026"]["rows"]],
   [7.0])
eq("B9 nothing prior -> empty, and no carry claimed",
   EX.effective_series(ROWS, ["June 2026"])["June 2026"],
   {"rows": [], "carried_from": None, "carried_excluded": {}})
eq("B10 an unparseable month claims no carry rather than guessing",
   EX.effective_series(ROWS, ["nonsense"])["nonsense"],
   {"rows": [], "carried_from": None, "carried_excluded": {}})
eq("B11 an unparseable ROW never wins a carry",
   EX.effective_series([exp("B-1", "Rent", 5.0, "junk")], ["August 2026"])["August 2026"],
   {"rows": [], "carried_from": None, "carried_excluded": {}})
eq("B12 no rows at all -> every month empty", EX.effective_series([], ["July 2026"]),
   {"July 2026": {"rows": [], "carried_from": None, "carried_excluded": {}}})
eq("B13 no months asked for -> nothing invented", EX.effective_series(ROWS, []), {})
eq("B14 None inputs are tolerated, never raised", EX.effective_series(None, None), {})
_before = [dict(r) for r in ROWS]
EX.effective_series(ROWS, ["September 2026"])
eq("B15 the input rows are not mutated", ROWS, _before)
ok("B16 the series invents no dollar — every amount came from an input row",
   {r["amount"] for m in S.values() for r in m["rows"]} <= {r["amount"] for r in ROWS})

# ══════════════════════════════════════════════════════════════════════════════════════════════
print("\n§C THE EQUIVALENCE PROOF — the series and the single-period reader agree, month for month")
# ══════════════════════════════════════════════════════════════════════════════════════════════
class _Q:
    def __init__(self, rows, cols):
        self._rows, self._cols = rows, cols
        self._period = None

    def select(self, cols):
        for c in [c for c in cols.split(",") if c]:
            if c not in self._cols:
                raise RuntimeError(f"column {c} does not exist")
        self._sel = cols
        return self

    def eq(self, *_a, **_k):
        return self

    def in_(self, col, vals):
        if col == "period":
            self._period = [str(v) for v in vals]
        return self

    def limit(self, _n):
        return self

    def range(self, a, b):
        self._rng = (a, b)
        return self

    def order(self, *_a, **_k):
        return self

    def execute(self):
        rows = self._rows if self._period is None else [
            r for r in self._rows if str(r.get("period")) in self._period]
        keep = [c for c in self._sel.split(",") if c]
        return type("R", (), {"data": [{k: r.get(k) for k in keep} for r in rows]})()


class _Schema:
    def __init__(self, rows, cols):
        self._rows, self._cols = rows, cols

    def table(self, _name):
        return _Q(self._rows, self._cols)


class _Client:
    def __init__(self, rows, cols=("period", "store_code", "amount", "expense_name", "source_key")):
        self._rows, self._cols = rows, cols

    def schema(self, _s):
        return _Schema(self._rows, self._cols)


MONTHS = ["June 2026", "July 2026", "August 2026", "September 2026", "October 2026"]
FIXTURES = {
    "the live shape — rows stop in August, two months carry": ROWS,
    "a system-only prior month": [exp("B-1", "PTO", 9.0, "July 2026", source_key="payroll_gross")],
    "both spellings present": [exp("B-1", "Rent", 7.0, "2026-07"),
                               exp("B-2", "Rent", 8.0, "August 2026")],
    "nothing at all": [],
    "one month only, the newest asked for": [exp("B-9", "Rent", 1.0, "October 2026")],
    "a junk period alongside real ones": [exp("B-1", "Rent", 3.0, "junk"),
                                          exp("B-1", "Rent", 4.0, "July 2026")],
}
for label, rows in FIXTURES.items():
    series = EX.effective_series(rows, MONTHS)
    for m in MONTHS:
        io_rows, io_carried = EX.effective_expense_rows(
            _Client(rows), "org", m, list(__import__(
                "app.modules.account._period", fromlist=["x"]).period_keys(m)),
            "store_code,amount,expense_name")
        s_rows = series[m]["rows"]
        eq(f"C[{label}] {m}: same carried_from", series[m]["carried_from"], io_carried)
        eq(f"C[{label}] {m}: same money",
           sorted((r.get("store_code"), r.get("amount")) for r in s_rows),
           sorted((r.get("store_code"), r.get("amount")) for r in io_rows))

# ══════════════════════════════════════════════════════════════════════════════════════════════
print("\n§D THE FILTERED STATEMENT — every spelling, deduped, so widening cannot double")
# ══════════════════════════════════════════════════════════════════════════════════════════════
import app.modules.account.analysis as AN   # noqa: E402

ok("D1 the 'freshest wins' rule is PUBLIC so a second reader can dereference it",
   callable(getattr(AN, "dedupe_latest", None)))
_rows = [{"period": "September 2026", "statement_type": "pl", "scope_key": "store:A",
          "computed_at": "2026-10-01T00:00:00Z", "payload": {"n": 1}},
         {"period": "2026-09", "statement_type": "pl", "scope_key": "store:A",
          "computed_at": "2026-10-02T00:00:00Z", "payload": {"n": 2}}]
_d = AN.dedupe_latest(_rows)
eq("D2 one month under two spellings collapses to ONE row", len(_d), 1)
eq("D3 …and the newest computed_at wins", list(_d.values())[0]["payload"], {"n": 2})
eq("D4 two different stores stay two rows",
   len(AN.dedupe_latest(_rows[:1] + [dict(_rows[1], scope_key="store:B")])), 2)
eq("D5 an unparseable period has no month key, so the dedupe judges nothing",
   AN.dedupe_latest([dict(_rows[0], period="junk")]), {})

_sf = _code_only(_src(SFILT))
ok("D6 the filtered read widens to every spelling of the month",
   "_per.period_keys(period)" in _sf)
ok("D7 …and goes through the ONE dedupe, never a private copy",
   "_analysis.dedupe_latest(" in _sf)
ok("D8 no single-spelling period filter is left in the module",
   '.eq("period", period)' not in _sf and ".eq('period', period)" not in _sf)
# D9 — RE-EXPRESSED 2026-12-12 (§58.9), NOT LOOSENED. It asserted the literal text
# `eq("scope_key", "consolidated")` and `order("computed_at", desc=True)` somewhere in this module,
# which answered *"did those two lines survive"* and not *"is the rule kept"* — and it reddened the
# moment that read became the shared `scope_snapshot`, whose scope is an ARGUMENT (five private
# copies of this read existed, one of them asking for a period spelling the writer never stores).
# It now follows the mechanism: the consolidated skeleton comes from that home, and the home itself
# widens to every spelling and takes the newest.
_snap = re.search(r"def scope_snapshot\b[\s\S]*?(?=\ndef |\Z)", _sf)
ok("D9 the line-skeleton read widens too, and takes the newest",
   bool(_snap)
   and 'scope_snapshot(' in _sf
   and 'period_keys(' in _snap.group(0)
   and 'order("computed_at", desc=True)' in _snap.group(0)
   and 'dedupe_latest(' in _snap.group(0))
# D10 — the module must keep NO second "freshest wins" rule of its own. This used to be asserted as
# "the word `computed_at` does not appear above `filtered_statement`", which was a PROXY and stopped
# measuring the rule the moment the per-store snapshot read was extracted into `store_snapshots` (its
# `select` legitimately names the column so a report can say WHEN the figures were computed — index
# §60). A proxy that reddens on a correct change and would also pass a hand-rolled `max(...)` written
# below the split point is the §19.28 trap in both directions, so it now measures the rule itself:
# exactly one dereference of the ONE dedupe, and no private newest-wins picking anywhere.
# D10 — AND NOT A COUNT (§CORE-10). `== 1` went red the day a SECOND correct reader of this module
# dereferenced the one dedupe, which is the opposite of the defect it guards. What matters is that
# the rule has no second HOME here and no hand-rolled newest-wins picking anywhere.
ok("D10 the module defines no second 'freshest wins' loop of its own",
   "dedupe_latest(" in _sf
   and "def dedupe_latest" not in _sf
   and not any(t in _sf.replace(" ", "") for t in
               ("max(", "computed_at\"]>", "computed_at\")>", "key=lambdar:r[\"computed_at\"]",
                "key=lambdar:r.get(\"computed_at\")")))

# ══════════════════════════════════════════════════════════════════════════════════════════════
print("\n§E THE UN-WIRING LOCKS — no caller may go back to a second path or a defaulted verdict")
# ══════════════════════════════════════════════════════════════════════════════════════════════
_trend = _fn_src(ROUTER, "expenses_trend")
ok("E1 the trend endpoint exists and was found", bool(_trend))
ok("E2 …and dereferences the ONE carry-forward rule", "effective_series(" in _trend)
ok("E3 …and any store_expenses read it makes is CONSUMED by that rule, not by its own loop",
   ("store_expenses" not in _trend)
   or ("effective_series(" in _trend and "eff.get(" in _trend))
ok("E4 …and carries no literal row ceiling (index §19.48)",
   ".limit(" not in _trend)
ok("E5 …and still names no carrier, tenant or product (RULE TWO)",
   not any(w in _trend.lower() for w in ("boost", "luxelink", "cellfonz", "verizon", "total ")))
ok("E6 the trend reports WHICH month it carried, so a carried figure is never silent",
   "carried_from" in _trend)

_lc = _code_only(_src(LCOV))
_coll = _fn_src(LCOV, "commission_collisions")
ok("E7 the detector returns a verdict on every path",
   _coll.count("verdict") >= 2)
ok("E8 …and never returns a 0.0 total on the unconfigured path again",
   "total_double_booked\": 0.0" not in _coll and "'total_double_booked': 0.0" not in _coll)
ok("E9 the verdict vocabulary has ONE home and the detector reads it",
   "VERDICT_MEASURED" in _lc and "VERDICT_NOT_CONFIGURED" in _lc
   and '"measured"' in (_lc.split("VERDICT_MEASURED =") + ["", ""])[1][:40])
ok("E10 the verdict strings are not spelled a second time inside the detector",
   '"not_configured"' not in _coll and "'not_configured'" not in _coll)
ok("E11 the series rule has ONE home — the router does not re-implement the carry",
   "pick_carry_period" not in _code_only(_src(ROUTER)))
_ex = _code_only(_src(EXPFX))
ok("E12 effective_series dereferences the shared pure facts rather than re-deciding",
   "pick_carry_period(" in _fn_src(EXPFX, "effective_series")
   and "carryable_rows(" in _fn_src(EXPFX, "effective_series")
   and "manual_rows(" in _fn_src(EXPFX, "carryable_rows"))

# ══════════════════════════════════════════════════════════════════════════════════════════════
print("\n§F RULE TWO AND PURITY")
# ══════════════════════════════════════════════════════════════════════════════════════════════
for word in ("boost", "luxelink", "cellfonz", "verizon", "vidapay"):
    ok(f"F1 no '{word}' in the carry-forward rule", word not in _ex.lower())
    ok(f"F2 no '{word}' in the collision detector", word not in _lc.lower())
ok("F3 effective_series is pure — no client, no clock, no I/O",
   not any(t in _fn_src(EXPFX, "effective_series") for t in ("client", "datetime", "execute(")))
ok("F4 the expenses_effective module still imports nothing at module scope",
   [ln for ln in _ex.splitlines() if ln.startswith(("import ", "from "))] == [])
# …and the labour-row membership test it needs is DEREFERENCED, from inside the function, so the
# purity above and the one-home rule below are both kept rather than traded off against each other.
ok("F4b the derived-labour test is the vocabulary's, imported inside the function that uses it",
   "labour_vocabulary" in _fn_src(EXPFX, "carryable_rows")
   and "is_derived_row(" in _fn_src(EXPFX, "carryable_rows"))
ok("F5 analysis still imports only _period, so the statement proofs keep running app-free",
   [ln for ln in _code_only(_src(ANALYSIS)).splitlines()
    if ln.startswith(("import ", "from "))] == ["from app.modules.account import _period"])

# ══════════════════════════════════════════════════════════════════════════════════════════════
print("\n§G THE PER-STORE FOLD HAS ONE HOME (owner ask 2026-10-17, index §COMMCALC-18)")
# ══════════════════════════════════════════════════════════════════════════════════════════════
# `effective_series` says WHICH rows a month books; folding them per store was then re-spelled at
# every call site, and a reader that spells the fold differently gets a different store (the `b-1115`
# case-drift phantom, and the leading-street-number joins of §64). `totals_by_store` is that fold's
# ONE home. These locks fail the build if a caller stops dereferencing it, or if a second copy of the
# sum appears anywhere in the backend.
import re as _re

ok("G1 totals_by_store exists and is pure — no client, no clock, no I/O",
   not any(t in _fn_src(EXPFX, "totals_by_store") for t in ("client", "datetime", "execute(")))
ok("G2 the fold is INJECTED, so it is the store-identity home and never a second rule",
   "store_key_of" in _fn_src(EXPFX, "totals_by_store"))
ok("G3 totals_by_store states no store-identity rule of its own (no upper/squash/token split)",
   not any(t in _fn_src(EXPFX, "totals_by_store") for t in (".upper()", "squash", ".split()")))

_ro = _code_only(_src(ROUTER))
ok("G4 the expenses trend dereferences the fold instead of summing store_expenses itself",
   "totals_by_store(" in _fn_src(ROUTER, "expenses_trend"))
ok("G5 the Sales Comparison expense line dereferences BOTH homes — the carry rule and the fold",
   "effective_series(" in _fn_src(ROUTER, "sales_comparison")
   and "totals_by_store(" in _fn_src(ROUTER, "sales_comparison"))
ok("G6 ...and the store-identity home, because the sale feed spells a store by ADDRESS and "
   "store_expenses by CODE",
   "store_key(" in _fn_src(ROUTER, "sales_comparison"))

# NO SECOND COPY: a per-store sum over store_expenses rows, spelled anywhere but the one home. The
# shape searched for is the loop that was deleted — a `store_code` read feeding an `amount` sum.
_SECOND_COPY = _re.compile(
    r"get\(\s*['\"]store_code['\"]\s*\)[^\n]*\n(?:[^\n]*\n){0,3}?[^\n]*"
    r"(?:\+=\s*safe_float\(\s*r?\.?get\(\s*['\"]amount['\"]|\+=\s*amt\b)")
_hits = []
for _rel in (ROUTER, "app/modules/account/coa.py"):
    for _m in _SECOND_COPY.finditer(_code_only(_src(_rel))):
        _hits.append((_rel, _m.group(0).strip().splitlines()[0][:70]))
ok("G7 no second per-store expense fold anywhere in the router or the chart of accounts",
   not _hits, str(_hits))
# NEGATIVE CONTROL: the pattern the lock hunts for must actually be findable, or G7 passes blind.
ok("G8 G7's scanner is armed (it finds the retired loop in a control string)",
   bool(_SECOND_COPY.search(
       "        for r in cell['rows']:\n"
       "            code = str(r.get('store_code') or '').strip()\n"
       "            amt = safe_float(r.get('amount'))\n"
       "            by[code][p]['total'] += amt\n")))

# ══════════════════════════════════════════════════════════════════════════════════════════════
print("\n§H A CARRIED MONTH NEVER INHERITS THE PLATFORM'S OWN LABOUR "
      "(owner directive 2026-10-20, index §COMMCALC-23)")
# ══════════════════════════════════════════════════════════════════════════════════════════════
# Owner, verbatim: *"sepatember and october expeses wll be carried forward but salary and commisson
# shoudl be derived from the actuals"*. The carry rule now takes the org's labour vocabulary and
# refuses to carry the rows the platform fills in itself. The DANGER this section locks is the
# un-wiring one the house has already paid for three times (§19.18): a registry written and a caller
# left reading past it. Every live caller of the carry rule must PASS the vocabulary — a caller that
# stops passing it silently carries September's salary into October again, and the figures still
# look plausible, which is exactly why a human will not catch it.


def _calls_with_args(src, fname):
    """Every `fname(...)` in `src`, with its full argument text (balanced parens)."""
    out, i = [], 0
    needle = fname + "("
    while True:
        j = src.find(needle, i)
        if j < 0:
            return out
        k, depth = j + len(needle), 1
        while k < len(src) and depth:
            depth += 1 if src[k] == "(" else (-1 if src[k] == ")" else 0)
            k += 1
        out.append(src[j:k])
        i = k


_CARRY_CALLERS = (ROUTER, "app/modules/account/coa.py")
_unwired = []
for _rel in _CARRY_CALLERS:
    _code = _code_only(_src(_rel))
    for _fn in ("effective_series", "effective_expense_rows"):
        for _call in _calls_with_args(_code, _fn):
            if "derived_row_names" not in _call:
                _unwired.append((_rel, _fn, " ".join(_call.split())[:90]))
ok("H1 EVERY live caller of the carry rule passes the org's labour vocabulary",
   not _unwired, str(_unwired))
# NEGATIVE CONTROL: the scanner must be able to SEE an un-wired call, or H1 passes blind.
ok("H2 H1's scanner is armed (it catches a call that drops the vocabulary)",
   [c for c in _calls_with_args("x = effective_series(rows, months)\n", "effective_series")
    if "derived_row_names" not in c]
   and not [c for c in _calls_with_args(
       "effective_series(rows, months, _lvoc.derived_row_names(v))\n", "effective_series")
       if "derived_row_names" not in c])
ok("H3 all five readers are accounted for — the P&L, the GP report, the expenses trend, "
   "the Sales Comparison and the takeover evaluation",
   sum(len(_calls_with_args(_code_only(_src(r)), f))
       for r in _CARRY_CALLERS for f in ("effective_series", "effective_expense_rows")) == 5)

# ONE HOME for the membership test, and for the dollars that replace the refused rows.
_la = _code_only(_src("app/modules/commcalc/labour_actuals.py"))
ok("H4 the refused rows are replaced from ONE home, which derives no dollars of its own",
   "wages_by_store(" in _la and "rep_commissions" in _la
   and not any(t in _la for t in ("pay_rate", "* hours", "hours *")))
ok("H5 …and it is PURE where it claims to be — `fold` reads no client and no clock",
   not any(t in _fn_src("app/modules/commcalc/labour_actuals.py", "fold")
           for t in ("client", "datetime", "execute(")))
ok("H6 an unmeasured half is reported, never shipped as a zero (§19.49)",
   "measured" in _fn_src("app/modules/commcalc/labour_actuals.py", "by_store")
   and "measured" in _fn_src("app/modules/commcalc/labour_actuals.py", "as_expense_rows"))
# NO SECOND COPY of "is this row the platform's own labour". The vocabulary's `is_derived_row` is
# the only test; a surface that spells the row names itself is the divergence, and it is findable.
_LABOUR_LITERAL = _re.compile(r"['\"]Employee (?:Salaries|Commission)['\"]")
_lit = []
for _rel in (ROUTER, "app/modules/account/coa.py",
             "app/modules/commcalc/expenses_effective.py",
             "app/modules/commcalc/labour_actuals.py"):
    if _LABOUR_LITERAL.search(_code_only(_src(_rel))):
        _lit.append(_rel)
ok("H7 no caller spells the platform's own labour row names — the vocabulary is dereferenced",
   not _lit, str(_lit))
ok("H8 H7's scanner is armed", bool(_LABOUR_LITERAL.search("x = 'Employee Salaries'")))
# THE KEYING PLUMBING ALSO HAS ONE HOME: three readers need canonical→code, and three copies of it
# is how one of them later gets a fallback the others never got.
ok("H9 the readers key the actuals through ONE helper, not a copy per reader",
   _code_only(_src(ROUTER)).count("_labour_actuals_code_keyed(") >= 4
   and _code_only(_src(ROUTER)).count("store_identity_index(") <= 2)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
