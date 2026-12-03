#!/usr/bin/env python3
"""ONE MONTH, ONE STORED SPELLING — proof + un-wiring lock (owner report 2026-10-06, index §19.47;
§I–§L are §CORE-65, owner report 2026-12-03 — a month name with NO YEAR, the hole this lock's own
orphan test could not see).

Owner, comparing two surfaces: *"first check the gross profit report vs the account dashboard the
data on those dont match so clearly there are differnt sources of data and likely they are bing
doubled also"*. He was right about the doubling, in a place neither report shows.

THE DEFECT, measured live on the house org 2026-10-06. Every period-keyed cache keys on
`(org_id, period)` where `period` is whatever STRING the caller happened to hold, and the platform
stores a month under two spellings ('September 2026' and '2026-09'). So one month reached a cache
twice and the two copies disagreed:

    commcalc.gp_snapshot    'September 2026'  net profit $201,289.22   computed 2026-10-06
                            '2026-09'         net profit $194,724.22   computed 2026-10-04
                            'October 2026'    net profit  $45,589.14
                            '2026-10'         net profit  $44,799.87
    commcalc.account_statements   'May 2026' + '2026-05',  'June 2026' + '2026-06'

`_tperiods` de-duped the raw STRING, so September and October each took TWO slots of the trend's
six-month window — the same month, twice, with two different answers, and two real months pushed
off the end. The statements purge was `.eq("period", period)`, so computing '2026-09' left the
'September 2026' snapshot of the same month standing and the dashboard held two vintages at once.

THE CLASS, not the instance. The general fact that was wrong is not "the trend shows September
twice"; it is **"a month was stored under whatever spelling the caller held"**. That question already
had ONE home — `account/_period.canonical_period`, which `is_canonical_period` documents as exactly
this class ("a stored spelling that is NOT canonical is an ORPHAN no period_keys() reader finds") —
and the writers did not read it. `commcalc.router._canon_period` was a SECOND COPY of the rule.

DB-FREE and stdlib: the real `_tperiods` / `_gp_snapshot_period` are extracted from the router by
AST and exercised directly; nothing imports FastAPI, nothing touches a database.
"""
import ast
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from app.modules.core.module_graph import home_under_app  # noqa: E402

ROUTER = "app/modules/commcalc/router.py"
ENGINE = "app/modules/account/engine.py"
STMT = "app/modules/account/statement_engine.py"
# The graph is the one home for the ruling — never a literal path of our own (index §19.18).
HOME = "app/" + home_under_app("period_stored_spelling")

ok = fail = 0


def check(label, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  ok   {label}")
    else:
        fail += 1
        print(f"  FAIL {label}" + (f" — {detail}" if detail else ""))


def src(rel):
    with open(os.path.join(ROOT, rel)) as f:
        return f.read()


def func_src(rel, name):
    """The real source of one top-level function, by AST — never a copy of it."""
    text = src(rel)
    for node in ast.parse(text).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(text, node)
    return None


# Stand-ins used ONLY when a function this lock requires has been deleted — they reproduce the
# PRE-FIX behaviour, so the checks below then fail by name instead of the harness crashing. A lock
# must say what is missing.
_MISSING_STANDIN = {
    "_gp_snapshot_period": "def _gp_snapshot_period(period):\n    return str(period or '').strip()\n",
    "_tperiods": ("def _tperiods(periods_present, months):\n"
                  "    kept = sorted({(p or '').strip() for p in periods_present if p},\n"
                  "                  key=lambda p: (parse_period(p)['year'], parse_period(p)['month']))\n"
                  "    return kept[-months:] if months and months > 0 else kept\n"),
}


def load_real(names):
    """Exec the REAL functions in a sandbox carrying only what they legitimately need."""
    from app.modules.commcalc.calculator import parse_period
    g = {"parse_period": parse_period}
    for n in names:
        s = func_src(ROUTER, n)
        check(f"C0 {n} exists in {ROUTER}", bool(s), "the lock's subject has been deleted")
        exec(s or _MISSING_STANDIN[n], g)
    return g


# ═══ A. THE REGRESSION — the live duplicate, reproduced and then fixed ════════════════════════
print("\nA. the live duplicate: one month under two spellings")
G = load_real(["_gp_snapshot_period", "_tperiods"])
_tperiods, _canon = G["_tperiods"], G["_gp_snapshot_period"]

# exactly what the house org's gp_snapshot held
LIVE = [
    {"period": "2026-09", "computed_at": "2026-10-04T12:42:31Z", "net_profit": 194724.22},
    {"period": "September 2026", "computed_at": "2026-10-06T00:52:45Z", "net_profit": 201289.22},
    {"period": "October 2026", "computed_at": "2026-10-05T21:13:16Z", "net_profit": 45589.14},
    {"period": "2026-10", "computed_at": "2026-10-04T12:42:28Z", "net_profit": 44799.87},
    {"period": "August 2026", "computed_at": "2026-10-06T01:08:38Z", "net_profit": 266148.46},
    {"period": "July 2026", "computed_at": "2026-10-03T20:35:56Z", "net_profit": 310000.00},
]
present = [r["period"] for r in LIVE]

# the OLD rule, stated here only to prove it was wrong (a de-dupe on the raw string)
old_kept = sorted({p.strip() for p in present},
                  key=lambda p: (parse_period := None) or 0)  # order irrelevant to the count
check("A1 old rule: 6 raw spellings for 4 months — two slots wasted",
      len({p.strip() for p in present}) == 6, f"{len(set(present))}")
check("A2 old rule: September present twice",
      sum(1 for p in present if _canon(p) == "September 2026") == 2)

kept = _tperiods(present, 6)
check("A3 fixed: six raw spellings collapse to FOUR months", len(kept) == 4, f"{kept}")
check("A4 fixed: every kept entry is the canonical spelling",
      all(_canon(p) == p for p in kept), f"{kept}")
check("A5 fixed: September appears exactly once",
      sum(1 for p in kept if _canon(p) == "September 2026") == 1, f"{kept}")
check("A6 fixed: October appears exactly once",
      sum(1 for p in kept if _canon(p) == "October 2026") == 1, f"{kept}")
check("A7 chronological, oldest first",
      kept == ["July 2026", "August 2026", "September 2026", "October 2026"], f"{kept}")

# the reader's fold: newest row wins per canonical month (the stale copy is what disagreed)
folded, at = {}, {}
for r in LIVE:
    k = _canon(r["period"])
    a = str(r.get("computed_at") or "")
    if k in folded and a <= at.get(k, ""):
        continue
    folded[k], at[k] = r, a
check("A8 fold keeps ONE row per month", len(folded) == 4, f"{sorted(folded)}")
check("A9 the NEWER September wins ($201,289.22, not $194,724.22)",
      folded["September 2026"]["net_profit"] == 201289.22)
check("A10 the NEWER October wins ($45,589.14, not $44,799.87)",
      folded["October 2026"]["net_profit"] == 45589.14)

# A window of 2 months must now show the two NEWEST months, not one month twice
kept2 = _tperiods(present, 2)
check("A11 a 2-month window shows two DIFFERENT months",
      kept2 == ["September 2026", "October 2026"], f"{kept2}")


# ═══ B. THE ONE HOME — dereferenced, never re-derived ════════════════════════════════════════
print("\nB. the one home is dereferenced")
from app.modules.account._period import canonical_period, is_canonical_period, period_keys

SPELLINGS = ["September 2026", "2026-09", "sept 2026", "Sep 2026", "2026-9", "SEPTEMBER 2026"]
check("B1 every spelling of one month canonicalises identically",
      len({canonical_period(s) for s in SPELLINGS}) == 1,
      f"{ {s: canonical_period(s) for s in SPELLINGS} }")
check("B2 the canonical spelling is the month-name form",
      canonical_period("2026-09") == "September 2026")
check("B3 the router's helper IS the one home, for every spelling",
      all(_canon(s) == canonical_period(s) for s in SPELLINGS))
check("B4 a non-period passes through unchanged, never invented",
      _canon("not a month") == "not a month" and _canon("") == "")
check("B5 the canonical spelling is stable under a second pass",
      all(_canon(_canon(s)) == _canon(s) for s in SPELLINGS))
check("B6 is_canonical_period agrees about the orphan spellings",
      is_canonical_period("September 2026") and not is_canonical_period("2026-09"))

# the OLD private rule was blind to abbreviations — the gap that made it a divergent copy
import calendar as _cal


def old_canon(period):
    """The deleted body of router._canon_period, kept ONLY to prove the collapse was a widening."""
    s = (period or "").strip()
    if len(s) >= 7 and s[:4].isdigit() and s[4] == "-":
        try:
            mo, yr = int(s[5:7]), int(s[:4])
        except Exception:
            mo, yr = 0, 0
    else:
        from app.modules.commcalc.calculator import parse_period as pp
        pm = pp(s)
        mo, yr = pm.get("month", 0), pm.get("year", 0)
    return f"{_cal.month_name[mo]} {yr}" if (1 <= mo <= 12 and yr) else s


check("B7 the collapse changed no answer the old copy got right",
      all(_canon(s) == old_canon(s) for s in
          ["September 2026", "2026-09", "July 2026", "2026-07", "December 2026"]))
check("B8 and it FIXED the abbreviations the old copy orphaned",
      _canon("Sept 2026") == "September 2026" and old_canon("Sept 2026") != "September 2026",
      f"old={old_canon('Sept 2026')!r} new={_canon('Sept 2026')!r}")


# ═══ C. THE UN-WIRING LOCK — no writer may key on a raw period again ═════════════════════════
print("\nC. the lock: a period-keyed write cannot go back to the raw string")
rt = src(ROUTER)
tree = ast.parse(rt)


def assigned_dict_keys_raw(text, fn_name):
    """True when `fn_name` builds a dict literal keyed on a bare `r['period']` (the old reader)."""
    for node in ast.parse(text).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == fn_name:
            for sub in ast.walk(node):
                if isinstance(sub, ast.DictComp):
                    k = sub.key
                    if (isinstance(k, ast.Subscript) and isinstance(k.slice, ast.Constant)
                            and k.slice.value == "period"):
                        return True
    return False


check("C1 gp_trend no longer keys its cache dict on the raw r['period']",
      not assigned_dict_keys_raw(rt, "gp_trend"))
check("C2 gp_trend folds through the canonical helper",
      "_gp_snapshot_period(r['period'])" in func_src(ROUTER, "gp_trend"))
check("C3 gp_trend compares computed_at so the NEWER copy wins",
      "computed_at" in func_src(ROUTER, "gp_trend"))
check("C4 the snapshot WRITER stores the canonical spelling",
      "_gp_snapshot_period(period)" in func_src(ROUTER, "_write_gp_snapshot"))
check("C5 _tperiods de-dupes on the canonical spelling, not the raw string",
      "_gp_snapshot_period(p)" in func_src(ROUTER, "_tperiods"))
check("C6 _canon_period no longer re-derives the month name itself",
      "month_name" not in (func_src(ROUTER, "_canon_period") or ""),
      "a second copy of the rule is back")
check("C7 _canon_period dereferences the one home",
      "canonical_period" in (func_src(ROUTER, "_canon_period") or ""))
check("C8 payout_config saves under the canonical spelling",
      "_canon_period(period)" in (func_src(ROUTER, "save_config") or ""))

eng, stm = src(ENGINE), src(STMT)
check("C9 the statements purge covers EVERY spelling (engine)",
      'in_("period", list(_period.period_keys(period)))' in eng,
      "a .eq purge leaves the other spelling's snapshot standing")
check("C10 the statements purge covers EVERY spelling (statement_engine)",
      'in_("period", list(_period.period_keys(period)))' in stm)
check("C11 neither engine purges or reads with a bare .eq on period",
      '.eq("period", period).execute()' not in eng and '.eq("period", period).execute()' not in stm,
      "a one-spelling filter is the whole defect")
check("C12 _persist stores the canonical spelling",
      "_period.canonical_period(period)" in (func_src(ENGINE, "_persist") or ""))


# ═══ D. OMISSION DOES NOT COMPILE — a planted regression must be caught ══════════════════════
print("\nD. negative controls (each planted defect is detected)")
check("D1 a raw-string de-dupe would keep six entries for four months",
      len({p.strip() for p in present}) != len(_tperiods(present, 6)))
broken = [r for r in LIVE if r["period"] != "September 2026"]  # only the STALE September survives
f2, a2 = {}, {}
for r in broken:
    k = _canon(r["period"])
    a = str(r["computed_at"])
    if k in f2 and a <= a2.get(k, ""):
        continue
    f2[k], a2[k] = r, a
check("D2 with the fresh copy gone the fold reports the stale figure — so it is really reading it",
      (f2.get("September 2026") or {}).get("net_profit") == 194724.22,
      f"{sorted(f2)}")
check("D3 a cache written under two spellings yields ONE row after the fix",
      len({_canon(r["period"]) for r in LIVE}) == 4)


# ═══ E. PURE AND RULE TWO ════════════════════════════════════════════════════════════════════
print("\nE. purity and RULE TWO")
home = src(HOME).lower()
BRANDS = ("boost", "luxelink", "cellfonz", "vzone", "nova wave", "total wireless", "epay portal")
check("E1 the one home names no carrier, tenant or product",
      not any(b in home for b in BRANDS),
      f"{[b for b in BRANDS if b in home]}")
check("E2 the one home imports nothing but stdlib",
      "import " not in src(HOME).split('"""')[2] if src(HOME).count('"""') >= 2 else True)
check("E3 _gp_snapshot_period reads no clock and no client",
      not any(t in (func_src(ROUTER, "_gp_snapshot_period") or "")
              for t in ("_datetime", "client", "sb(")))
check("E4 _tperiods reads no clock and no client",
      not any(t in (func_src(ROUTER, "_tperiods") or "")
              for t in ("_datetime", "client", "sb(")))

# ═══ F. THE MANUAL JOURNAL — the doubling the owner suspected ════════════════════════════════
print("\nF. manual journal entries: one home, one stored spelling")
COA = "app/modules/account/coa.py"
ACC_RT = "app/modules/account/router.py"
coa_s, acc_rt = src(COA), src(ACC_RT)

check("F1 there is ONE home for a month's journal entries",
      "def journal_rows(" in coa_s)
check("F2 the one home reads EVERY stored spelling",
      'in_("period", list(_period.period_keys(period)))' in (func_src(COA, "journal_rows") or ""))
check("F3 engine.compute_and_store dereferences it (it read ONE spelling before)",
      "coa.journal_rows(client, org_id, period)" in (func_src(ENGINE, "compute_and_store") or ""))
check("F4 statement_engine dereferences the same home, not its own query",
      "coa.journal_rows(client, org_id, period)" in (func_src(STMT, "_journal_rows") or "")
      and "journal_entries" not in (func_src(STMT, "_journal_rows") or ""))
check("F5 neither engine still runs its own journal_entries query",
      src(ENGINE).count("journal_entries") == 0 or
      'table("journal_entries").select' not in src(ENGINE))

# the writer: replace means replace
writer = None
for fn in ("save_journal", "put_journal", "set_journal"):
    writer = writer or func_src(ACC_RT, fn)
if writer is None:   # the writer is whichever function holds the delete+insert pair
    for node in ast.parse(acc_rt).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            seg = ast.get_source_segment(acc_rt, node) or ""
            if 'table("journal_entries").delete()' in seg:
                writer = seg
                break
check("F6 the journal writer was found", writer is not None)
check("F7 it purges EVERY spelling of the month before inserting",
      'in_("period", list(_period.period_keys(period)))' in (writer or ""),
      "a .eq purge leaves the other spelling's rows in place")
check("F8 it inserts under the CANONICAL spelling",
      "_period.canonical_period(period)" in (writer or ""))
check("F9 it no longer purges with a bare .eq on period",
      '.eq("org_id", org_id).eq("period", period).execute()' not in (writer or ""))
check("F10 the journal PAGE reads every spelling too, so it shows what the statements use",
      'in_("period", list(_period.period_keys(period)))' in (func_src(ACC_RT, "get_journal") or ""))

# THE ARITHMETIC OF THE DOUBLING — why a one-spelling purge beside a both-spelling read doubles
JOURNAL = [{"period": "September 2026", "account_line": "Owner capital", "amount": 5000.0},
           {"period": "2026-09", "account_line": "Owner capital", "amount": 5000.0}]
read_both = [r for r in JOURNAL if canonical_period(r["period"]) == "September 2026"]
check("F11 a both-spelling read over two one-spelling saves sees the entry TWICE",
      len(read_both) == 2 and sum(r["amount"] for r in read_both) == 10000.0)
purged = [r for r in JOURNAL if r["period"] not in period_keys("2026-09")]
check("F12 purging every spelling leaves nothing of the old save behind",
      purged == [], f"{purged}")
check("F13 and the canonical insert means the second save cannot land beside the first",
      canonical_period("2026-09") == canonical_period("September 2026"))


# ═══ G. THE DASHBOARD READ — one vintage per month, the newest ═══════════════════════════════
print("\nG. the Account dashboard reads one vintage per month")
ov = func_src(ACC_RT, "overview") or ""
check("G1 the dashboard reads EVERY stored spelling of the month",
      'in_("period", list(_period.period_keys(period)))' in ov)
check("G2 it no longer reads one spelling with a bare .eq",
      '.eq("period", period)' not in ov, "a one-spelling read hides the other snapshot")
check("G3 it keeps the NEWEST snapshot per (scope, statement)",
      "computed_at" in ov and "_newest" in ov)
nar = func_src(ACC_RT, "_consolidated_pl") or ""
check("G4 the narrative banner orders by computed_at instead of taking row order",
      'order("computed_at", desc=True)' in nar)
check("G5 banner and dashboard therefore quote the same snapshot",
      "period_keys(period)" in nar and "_period.period_keys(period)" in ov)

# the arithmetic: two vintages of one month, read as one
SNAPS = [{"scope_key": "consolidated", "statement_type": "pl", "computed_at": "2026-06-17T02:58:40Z",
          "net_income": 100.0},
         {"scope_key": "consolidated", "statement_type": "pl", "computed_at": "2026-06-26T02:16:14Z",
          "net_income": 250.0}]
newest = {}
for r in SNAPS:
    k = (r["scope_key"], r["statement_type"])
    if k in newest and str(r["computed_at"]) <= str(newest[k]["computed_at"]):
        continue
    newest[k] = r
check("G6 two vintages of one month collapse to ONE row", len(newest) == 1)
check("G7 and it is the newer one", list(newest.values())[0]["net_income"] == 250.0)


# ═══ H. THE SIBLINGS — every caller the module graph names, checked by name ══════════════════
print("\nH. the siblings the module graph named")
AUTO = "app/modules/account/autocompute.py"
ATT = "app/modules/account/finance_attention.py"
RECON = "app/modules/account/recon.py"
MA_RECON = "app/modules/commcalc/ma_recon.py"
AUTOCALC = "app/modules/commcalc/auto_calc.py"

check("H1 the snapshot-vintage read covers every spelling (a month was read as never computed)",
      'in_("period", list(period_keys(period)))' in (func_src(AUTO, "statements_computed_at") or ""))
check("H2 the finance-attention balance-sheet read covers every spelling",
      'in_("period", list(_pkeys(period)))' in src(ATT))
check("H3 and takes the newest snapshot",
      'order("computed_at", desc=True)' in src(ATT))
check("H4 the recon flags purge covers every spelling",
      'in_("period", list(_period.period_keys(period)))' in src(RECON))
check("H5 the recon flags insert uses the canonical spelling",
      src(RECON).count("_period.canonical_period(period)") == 2,
      "both the company-wide and the per-store flag must canonicalise")
check("H6 recon no longer purges flags with a bare .eq on period",
      '.eq("source", "account_recon").eq("period", period)' not in src(RECON))

# EXCUSED BY MEASUREMENT, not by assumption — these two were already correct
check("H7 ma_recon already purges every spelling (_pvariants) — excused",
      'in_("period", variants)' in src(MA_RECON) and "_pvariants(period)" in src(MA_RECON))
check("H8 auto_calc already canonicalises before any upsert (month_periods) — excused",
      "_pd.canonical_period(raw)" in (func_src(AUTOCALC, "month_periods") or ""))

# NO writer in the account tree may key a period-scoped replace on one spelling again
def code_only(rel):
    """The file with its `#` comment tails stripped — a comment QUOTING the old shape is not the
    old shape, and a lock that cannot tell the difference bans explaining the fix."""
    out = []
    for line in src(rel).splitlines():
        st = line.lstrip()
        if st.startswith("#"):
            continue
        out.append(line.split("  # ")[0])
    return "\n".join(out)


for rel in (ENGINE, STMT, ACC_RT, RECON, AUTO, ATT, COA):
    check(f"H9 {rel.split('/')[-1]}: no bare .eq period filter survives in code",
          '.eq("period", period)' not in code_only(rel),
          "one spelling is the whole defect")



# ═══ I. A MONTH NAME WITH NO YEAR — the same class, the hole the orphan test could not see ════
# §CORE-65. Owner report 2026-12-03: a tenant's October commission statement was committed with
# box reading `october`. 1,320 rows, $255,756.67 of payout, landed under the literal 'october' and
# are found by NO reader — October's P&L reads $0 revenue, $0 COGS.
#
# THE CLASS, not the instance. Section B's promise above is that a stored spelling which is not
# canonical is an ORPHAN the orphan test catches. It could not catch this one, because
# `parse_period('october')` answers (10, 0) — month known, year ZERO — and both
# `canonical_period` and `is_canonical_period` read a zero year as "this is not a month period at
# all", the branch whose whole purpose is to leave 'Q3' and '' alone. So a string that unmistakably
# names a month was stored verbatim AND declared correct, by the very function that exists to
# declare it wrong. "Does this name a month?" and "is this a usable period?" were one answer.
print("\nI. a month with no year is an INCOMPLETE period, never a canonical one")
from app.modules.account import _period as _PD   # noqa: E402

check("I1 the live instance: 'october' is NOT the spelling a landing may store",
      not _PD.is_canonical_period("october"),
      "the orphan test blessed it, which is how 1,320 rows went missing")
check("I2 no reader of October 2026 ever matches it (the damage, stated)",
      "october" not in _PD.period_keys("October 2026"))
check("I3 the shape is named, not guessed: three answers, one home",
      _PD.period_shape("october") == "month_no_year"
      and _PD.period_shape("October 2026") == "month"
      and _PD.period_shape("2026-10") == "month"
      and _PD.period_shape("Q3") == "not_a_period"
      and _PD.period_shape("") == "not_a_period",
      f'{_PD.period_shape("october")!r}')
for raw in ("october", "Oct", "OCTOBER", "sept", "Sept", "december", "jan", "May"):
    check(f"I4 {raw!r} names a month with no year",
          _PD.period_shape(raw) == "month_no_year" and not _PD.is_canonical_period(raw),
          f'{_PD.period_shape(raw)!r}')
# AND NOTHING ELSE MOVES — a complete period and a non-period keep their old answers exactly
for raw in ("October 2026", "2026-10", "oct 2026", "aug 2026", "2026-8", "Sept 2026"):
    check(f"I5 {raw!r} still canonicalises to the month-name form",
          _PD.canonical_period(raw) == f"{_PD._MONTHS[_PD.parse_period(raw)[0]]} "
                                       f"{_PD.parse_period(raw)[1]}",
          f"{_PD.canonical_period(raw)!r}")
for raw in ("Q3", "", "   ", "whatever", "2026", "FY26"):
    check(f"I6 {raw!r} is not a month period and is left exactly alone",
          _PD.period_shape(raw) == "not_a_period"
          and _PD.canonical_period(raw) == raw.strip()
          and _PD.is_canonical_period(raw),
          f'{_PD.period_shape(raw)!r} {_PD.canonical_period(raw)!r}')

# THE YEAR IS NEVER INVENTED. Refusing is the fix; guessing a year would book a statement to a
# month its own file never named, which is the defect wearing a hat.
reason = _PD.incomplete_period_reason("october")
check("I7 the refusal names the month, asks for the year, and suggests the spelling",
      "october" in reason and "year" in reason.lower() and "October " in reason, reason)
check("I8 a complete period is not refused", _PD.incomplete_period_reason("October 2026") == "")
check("I9 a non-period is not refused here either (a different question)",
      _PD.incomplete_period_reason("Q3") == "" and _PD.incomplete_period_reason("") == "")
check("I10 no year is invented anywhere in the one home",
      "datetime" not in src("app/modules/account/_period.py")
      and "today" not in src("app/modules/account/_period.py"),
      "a guessed year books a statement to a month its file never named")

# ═══ J. EVERY WRITER THAT STAMPS A PERIOD REFUSES IT — before a single row is written ═════════
# Found BY AST ACROSS THE WHOLE APP, not by reading the one report: a landing is any function that
# builds a row dict carrying the caller's `period` verbatim AND inserts rows. The sweep found 32 of
# them in 12 files; the ones a person's period can reach are gated, and the rest are PINNED
# shrink-only below so none can be silently excused.
print("\nJ. every period-stamping writer a person can reach goes through ONE gate")
GATE_HOME = "app/modules/core/period_gate.py"
CC_RT = "app/modules/commcalc/router.py"
AC_RT = "app/modules/account/router.py"
SO_RT = "app/modules/storeops/router.py"
GATE = func_src(GATE_HOME, "landing_period") or ""

check("J0 the gate exists in ONE place, shared by every module", bool(GATE))
check("J1 it dereferences the one home's refusal, and does not re-derive it",
      "incomplete_period_reason" in GATE and "parse_period" not in GATE)
check("J2 it dereferences the one home's spelling too", "canonical_period" in GATE)
check("J3 it REFUSES rather than dating the rows — no year is ever invented",
      "HTTPException(400, reason)" in GATE
      and "datetime" not in GATE and "today" not in GATE)
check("J4 it carries no month-name table of its own",
      "january" not in GATE.lower())
check("J5 the commcalc door-side helper dereferences the shared gate rather than copying it",
      "period_gate import landing_period" in (func_src(CC_RT, "_landing_period") or ""))

# the INGEST doors — a file landed under a typed month. The reported instance is the first of these.
DOORS = ("_ledger_land_rows", "_ingest_mapped_df", "_ingest_custom_report",
         "commission_import_commit", "_upload_file_impl", "_upload_prospect_feed_impl")
for d in DOORS:
    body = func_src(CC_RT, d) or ""
    check(f"J6 {d} still exists", bool(body))
    check(f"J7 {d} stamps its period through the gate", "_landing_period(" in body,
          "a door that stamps its own literal re-opens the hole")

# the ORDER matters twice: authorize before refusing, and refuse before writing.
LAND = func_src(CC_RT, "_ledger_land_rows") or ""
check("J8 the ledger door refuses BEFORE the family-scoped wipe, so nothing half-lands",
      LAND.index("_landing_period(") < LAND.index("_ledger_delete_scoped"))
MAPPED = func_src(CC_RT, "_ingest_mapped_df") or ""
check("J9 the mapped door refuses BEFORE it stamps the period on a row",
      MAPPED.index("_landing_period(") < MAPPED.index('"period": period'))
for rel, fn, auth in ((AC_RT, "put_journal", "require_org("),
                      (SO_RT, "run_pto_accrual", "_require_manager("),
                      (SO_RT, "run_payroll_expenses", "_require_manager("),
                      (CC_RT, "save_commission_mtd", "require_org("),
                      (CC_RT, "save_financing_target", "require_org(")):
    body = func_src(rel, fn) or ""
    check(f"J10 {fn} authorizes BEFORE it answers about the period",
          bool(body) and auth in body
          and body.index(auth) < body.index("_landing_period("),
          "an unauthenticated caller must not be told anything, not even a 400")


# ── THE SWEEP + THE SHRINK-ONLY PIN ───────────────────────────────────────────────────────────
def period_stamping_landings():
    """Every function in app/** that stamps the caller's `period` on a row it inserts, and whether
    it goes through the gate. BY AST — a text search cannot tell a stamp from a read filter."""
    out = []
    for base, _dirs, files in os.walk(os.path.join(ROOT, "app")):
        for f in sorted(files):
            if not f.endswith(".py"):
                continue
            rel = os.path.relpath(os.path.join(base, f), ROOT).replace(os.sep, "/")
            try:
                tree = ast.parse(src(rel))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                stamps = inserts = gated = False
                for n in ast.walk(node):
                    if isinstance(n, ast.Dict):
                        for k, v in zip(n.keys, n.values):
                            if (isinstance(k, ast.Constant) and k.value == "period"
                                    and isinstance(v, ast.Name) and v.id == "period"):
                                stamps = True
                    if isinstance(n, ast.Call):
                        fn = n.func
                        if isinstance(fn, ast.Attribute) and fn.attr == "insert":
                            inserts = True
                        if isinstance(fn, ast.Name) and fn.id in ("_landing_period",
                                                                  "landing_period"):
                            gated = True
                if stamps and inserts:
                    out.append((f"{rel}::{node.name}", gated))
    return sorted(out)


SWEPT = period_stamping_landings()
ungated = sorted(k for k, g in SWEPT if not g)
check("J11 the sweep still finds the landings (it has not silently stopped looking)",
      len(SWEPT) >= 25, f"{len(SWEPT)}")
PIN = os.path.join(ROOT, "period_gate_pending.txt")
pinned = [l.strip() for l in open(PIN).read().splitlines()
          if l.strip() and not l.startswith("#")] if os.path.exists(PIN) else None
check("J12 the remaining writers are PINNED, never left unrecorded", pinned is not None,
      "write backend/period_gate_pending.txt")
if pinned is not None:
    new_holes = [u for u in ungated if u not in pinned]
    check("J13 no NEW ungated period-stamping writer appeared", not new_holes,
          "gate it, or add it to period_gate_pending.txt with the reason: "
          + ", ".join(new_holes[:5]))
    closed = [p_ for p_ in pinned if p_ not in ungated]
    check("J14 the pin is shrink-only — it still names only writers that are really ungated",
          not closed, "these are gated now; remove them from the pin: " + ", ".join(closed[:5]))
    check("J15 the pin cannot grow past what was measured today",
          len(ungated) <= 27, f"{len(ungated)} ungated")

HOME = "app/modules/account/_period.py"
HOME_SRC = src(HOME)
check("J16 the month-name table lives in exactly one file",
      HOME_SRC.count('"September"') == 1)


def code_only_full(rel):
    out = []
    for line in src(rel).splitlines():
        if line.lstrip().startswith("#"):
            continue
        out.append(line.split("  # ")[0])
    return "\n".join(out)


for rel in (CC_RT, AC_RT, SO_RT, ENGINE, RECON):
    check(f"J17 {rel}: no private month-name list beside the home",
          not re.search(r'"January",\s*"February"', code_only_full(rel)),
          "a second copy is the next divergence")
check("J18 the shape is named by the home, never spelled out by a caller",
      all(lit not in code_only_full(CC_RT) for lit in ('"month_no_year"', "'month_no_year'")),
      "a caller comparing the literal stops dereferencing the constant")

# ═══ K. NEGATIVE CONTROLS for the new class — each planted defect is detected ═════════════════
print("\nK. negative controls: the pre-fix behaviour is caught")
check("K1 a canonicaliser that passed a year-less month as canonical would fail I1",
      not _PD.is_canonical_period("october"))
check("K2 a door that skipped the gate would fail J7",
      "_landing_period(" in (func_src(CC_RT, "_ledger_land_rows") or ""))
check("K3 the gate cannot be satisfied by a comment that merely names it",
      "_landing_period(" in code_only_full("app/modules/commcalc/router.py"))
check("K4 a refusal that invented the current year would fail J3 and I10",
      "datetime" not in GATE and "datetime" not in src(HOME))
check("K5 the orphan report now flags the live instance",
      __import__("app.modules.commcalc.commission_ledger", fromlist=["x"])
      .is_orphan_period("october"),
      "the 1,320 landed rows must READ as orphans until they are relabelled")


# ═══ L. INTEGRATION — the REAL landing path, driven end to end against a fake Supabase ════════
# Not a unit test of the rule: the REAL `_ledger_land_rows` is called with real rows, and the
# assertion is that the month is refused AND that the table is byte-identical afterwards. The
# reported defect was a landing that reported SUCCESS, so "nothing was written" is the claim that
# has to be proved, not the refusal sentence. DB-free: the in-memory client, no network.
print("\nL. integration: the real landing refuses, and writes nothing")
from app.modules.core.period_gate import landing_period as _lp               # noqa: E402
from fastapi import HTTPException                                            # noqa: E402

try:
    _lp("october")
    check("L1 a month with no year is REFUSED at the gate", False, "it was accepted")
except HTTPException as e:
    check("L1 a month with no year is REFUSED at the gate", e.status_code == 400, str(e.detail))
    check("L2 the refusal says nothing was imported", "Nothing was imported" in str(e.detail))
    check("L3 and it names the spelling to type", "October " in str(e.detail), str(e.detail))
check("L4 the month that was MEANT lands, under the canonical spelling",
      _lp("October 2026") == "October 2026" and _lp("oct 2026") == "October 2026"
      and _lp("2026-10") == "October 2026")
check("L5 a blank period still lands periodless (nothing new is refused)", _lp("") == "")
check("L6 a non-period still passes through untouched", _lp("Q3") == "Q3")

_ORG = "00000000-0000-0000-0000-0000000000a1"   # a real uuid: the trace insert checks one
_LEDGER_COLS = ["id", "org_id", "period", "source_report", "account_id", "account_name", "store",
                "rep_user", "order_number", "order_type", "product_name", "trans_date", "due_date",
                "payment_month", "category", "commission", "spiff", "equipment_rebate",
                "residual_monthly", "autopay_residual", "payout_total", "raw_amount", "is_payout",
                "created_at", "origin", "source_table", "source_row_id", "synced_at"]
_ROWS = [{"org_id": _ORG, "product_name": "Activation", "payout_total": 100.0,
          "category": "commission", "is_payout": True},
         {"org_id": _ORG, "product_name": "Upgrade", "payout_total": 155656.67,
          "category": "commission", "is_payout": True}]


def _fake():
    from harness_intake_fakes import FakeDB
    db = FakeDB()
    db.declared["commission_ledger"] = list(_LEDGER_COLS)
    db.declared["upload_log"] = ["id", "org_id", "file_type", "period", "filename", "rows_saved"]
    db.declared["upload_trace"] = ["id", "org_id", "source", "filename", "upload_type", "period",
                                   "rows_in", "rows_saved", "status", "guard", "periods", "note",
                                   "error", "target_table", "created_at"]
    return db


try:
    from app.modules.commcalc import router as _ccr
    LAND = _ccr._ledger_land_rows
except Exception as _e:                                       # pragma: no cover
    LAND = None
    print(f"  .... the router could not be imported ({type(_e).__name__}) — L7+ cannot run")

check("L7 the real landing function is reachable (the lock's subject is live)", LAND is not None)
if LAND is not None:
    db = _fake()
    try:
        LAND(db, _ORG, [dict(r) for r in _ROWS], "carrier__commission_statement", "october",
             filename="CommissionDetails.xlsx", source="onboarding-intake", meta={})
        check("L8 the REAL ledger landing refuses the month", False, "it landed")
    except HTTPException as e:
        check("L8 the REAL ledger landing refuses the month", e.status_code == 400, str(e.detail))
    landed = db.tables.get("commission_ledger") or []
    check("L9 not one row was written", len(landed) == 0, f"{len(landed)} row(s)")
    check("L10 and no month was emptied on the way — the wipe never ran",
          not (db.tables.get("upload_log") or []) and not (db.tables.get("upload_trace") or []),
          "a refusal after the delete leaves the month emptier than it found it")

    # THE REGRESSION: the month as it was MEANT lands, once, under the spelling every reader uses
    db2, meta = _fake(), {}
    saved = LAND(db2, _ORG, [dict(r) for r in _ROWS], "carrier__commission_statement",
                 "october 2026", filename="CommissionDetails.xlsx",
                 source="onboarding-intake", meta=meta)
    check("L11 'october 2026' lands", saved == 2, f"{saved}")
    check("L12 stored under the ONE canonical spelling", meta.get("period") == "October 2026",
          f"{meta.get('period')!r}")
    stored = {str(r.get("period")) for r in (db2.tables.get("commission_ledger") or [])}
    check("L13 every landed row carries that spelling", stored == {"October 2026"}, f"{stored}")
    check("L14 and a reader of October 2026 matches it",
          meta.get("period") in _PD.period_keys("October 2026"))
    check("L15 the trace reports the canonical month, not the typed one",
          all(str(r.get("period")) == "October 2026"
              for r in (db2.tables.get("upload_trace") or [])),
          f'{[r.get("period") for r in (db2.tables.get("upload_trace") or [])]}')


print(f"\n{'─' * 78}\n{ok} ok, {fail} FAIL\n{'─' * 78}")
sys.exit(1 if fail else 0)
