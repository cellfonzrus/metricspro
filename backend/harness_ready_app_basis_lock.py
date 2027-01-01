"""THE LOCK — "WHICH READY APP BASIS IS IN FORCE" HAS ONE HOME, AND IT CANNOT EVAPORATE AGAIN.

CLAUDE.md, "A fix is a DESIGN fix or it is not a fix": *"One fact, one home, dereferenced — never
copied… Lock it so it cannot un-wire."*

THE INSTANCE (production, read-only 2026-11-29, house org). Carrier App % was blank on every rep for
October and November 2026. Not an upload failure: the numerator `raw_dlar_rep.boost_ready_bounty`
arrived every month (Sep 426 · Oct 452 · Nov 377) and gross adds with it. `commcalc.payout_config` is
keyed (org_id, period), the owner's 2026-09-27 ruling was stored on the SEPTEMBER row, and the pay
engine read `cfg.get('kpi_boostapp_basis')` off the ONE row for the period it was calculating. So the
ruling applied to September — 40 of 44 reps scored, up to 90.3% — and the month after it, whose row
carried NULL, fell back to `feed_prepaid`, whose denominator (`ga_prepaid`) stopped arriving from the
portal in July 2026. November has no payout_config row at all. Both read `None` → `no_data`.

THE CLASS: **a POLICY declared for one period, read as if it described only that period.** A rate, a
window or a switch a tenant declares is not a month's figure; it stands until it is changed. Any
mechanism that makes the owner re-declare it monthly will be blank every month he forgets, and the
blank looks exactly like "nobody sold any".

WHAT FAILS THE BUILD
  (a) ONE HOME. `kpi_failing.basis_in_force` is the only place that decides WHICH period's
      declaration applies. No other module may walk payout_config rows looking for a basis, sort
      them by period, or `max()` over them.
  (b) THE ENGINE DEREFERENCES IT. `calculator.calc_rep_commissions` calls `basis_in_force` and does
      NOT call `resolve_boostapp_basis` on a single row's column as its answer.
  (c) THE GATHERING HANDS THE DECLARATIONS OVER. `router._calc_inputs` threads
      `boostapp_basis_declarations` into `cfg`, read org-scoped and WITHOUT a period filter — a
      period filter here is the defect restored.
  (d) NO SECOND MONTH VOCABULARY. `kpi_failing` dereferences `device_history` for the period-spelling
      duality and grows no month-name table of its own.
  (e) BEHAVIOURAL — the decision itself, driven for real: the live declaration shape, the carry
      forward, the blank that is not a declaration, the explicit revert that is, the typo that is
      reported rather than obeyed, and no backwards re-scoring.
  (f) NEGATIVE CONTROLS, each shown to fire.

Stdlib only, DB-free.    python3 backend/harness_ready_app_basis_lock.py
"""
import ast
import os
import re
import sys
from app.core.source_segment import source_segment  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import kpi_failing as kf        # noqa: E402  (pure)

APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app")
P = F = 0


def ok(label, cond, detail=""):
    global P, F
    if cond:
        P += 1
        print("  PASS  %s" % label)
    else:
        F += 1
        print("  FAIL  %s   %s" % (label, str(detail)[:400]))


def read(rel):
    with open(os.path.join(APP, rel), encoding="utf-8") as fh:
        return fh.read()


def body_of(src, func):
    """The source text of one top-level or nested function, so a scan cannot be satisfied by a
    mention somewhere else in a 50,000-line file."""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func:
            return source_segment(src, node) or ""
    return ""


def py_files():
    for root, _dirs, files in os.walk(APP):
        for name in sorted(files):
            if name.endswith(".py"):
                yield os.path.relpath(os.path.join(root, name), APP)


CALC = read("modules/commcalc/calculator.py")
ROUTER = read("modules/commcalc/router.py")
KPIF = read("modules/commcalc/kpi_failing.py")

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(a) ONE HOME — nobody else decides which period's declaration applies")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
ok("a1 the one home exists and is callable", callable(getattr(kf, "basis_in_force", None)))
ok("a2 it is declared in kpi_failing and nowhere else",
   sum(1 for rel in py_files() if "def basis_in_force(" in read(rel)) == 1)

# WHO MAY NAME THE COLUMN AT ALL. The home judges it; the gathering reads it out of the table; the
# engine keeps the single-row fallback for a caller that threads no declarations. Anywhere else, the
# column name is a second answer to the question this harness exists for.
COLUMN = "kpi_boostapp_basis"
COLUMN_EXCUSED = {
    "modules/commcalc/kpi_failing.py": "THE HOME — it judges the value and the declaration order.",
    "modules/commcalc/calculator.py": "the engine's single-row fallback for a caller with no declarations.",
    "modules/commcalc/router.py": "the gathering that reads the declarations out of payout_config.",
}
strays = [rel for rel in py_files() if COLUMN in read(rel) and rel not in COLUMN_EXCUSED]
ok("a3 no module outside the home, the engine and the gathering names the basis column",
   not strays, strays)

# A SECOND CARRY-FORWARD. Walking the rows and taking the latest is the decision itself; a copy of it
# is the divergence this lock forbids, and it does not have to mention the column to be one.
SECOND_SORT = re.compile(r"""(?:sorted|max|min)\s*\([^)\n]{0,160}(?:payout_config|basis_decl|"""
                         r"""boostapp_basis)""", re.I)
second = []
for rel in py_files():
    if rel == "modules/commcalc/kpi_failing.py":
        continue
    if SECOND_SORT.search(read(rel)):
        second.append(rel)
ok("a4 nothing else sorts or max()es declaration rows to pick one", not second, second)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(b) THE PAY ENGINE DEREFERENCES THE HOME")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
FN = body_of(CALC, "calc_rep_commissions")
ok("b1 calc_rep_commissions exists", bool(FN))
ok("b2 it calls the one home", "_kpi_failing.basis_in_force(" in FN)
ok("b3 it does NOT resolve the basis from a single row's column as its answer — the defect's own line",
   "_kpi_failing.resolve_boostapp_basis(cfg.get(" not in FN
   and "resolve_boostapp_basis(cfg[" not in FN)
ok("b4 it reads the declarations the gathering threads, rather than inventing a key",
   "boostapp_basis_declarations" in FN)
ok("b5 the basis it scores on is the home's own answer",
   re.search(r"_boostapp_basis\s*=\s*_boostapp_in_force\['basis'\]", FN) is not None)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(c) THE GATHERING HANDS THEM OVER — org-scoped, and NOT period-filtered")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
GATHER = body_of(ROUTER, "_calc_inputs")
ok("c1 _calc_inputs exists", bool(GATHER))
ok("c2 it threads the declarations into cfg",
   "'boostapp_basis_declarations':" in GATHER)
# Since §COMMCALC-109 (2026-12-08) the ROW-level read is unfiltered too — the payout-config
# carry-forward needs the same declaration history this basis needs — so the declarations are the
# SAME list (`cfg_rows`) rather than a second round trip for the same rows. Either spelling is
# accepted, and what is CHECKED is the fact: the list handed over was read with NO period filter.
UNFILTERED_READ = re.compile(r"cfg_rows\s*=\s*fetch\('payout_config'\)")
ok("c3 the declarations read carries NO period filter — a period filter IS the defect restored",
   (re.search(r"'boostapp_basis_declarations':\s*fetch\('payout_config'\)", GATHER) is not None
    or (re.search(r"'boostapp_basis_declarations':\s*cfg_rows", GATHER) is not None
        and UNFILTERED_READ.search(GATHER) is not None)),
   "the declarations must come from an UNFILTERED fetch('payout_config') — directly, or as the "
   "same unfiltered cfg_rows the §COMMCALC-109 carry-forward reads")
ok("c4 …and it goes through the same org-scoped reader as every other input (fetch), never a raw "
   "client call", "fetch('payout_config')" in GATHER
   and "table('payout_config')" not in GATHER)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(d) NO SECOND MONTH VOCABULARY in the home")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
ok("d1 kpi_failing dereferences the period-spelling home",
   "device_history as _dh" in KPIF and "_dh.period_sort_key(" in KPIF)
ok("d2 it spells no month name of its own",
   not re.search(r"['\"](?:january|february|march|april|june|july|august|september|october|"
                 r"november|december)['\"]", KPIF, re.I))
ok("d3 …and parses no period string by hand (no digit sniffing, no YYYY-MM split)",
   ".isdigit()" not in KPIF and 'split("-")' not in KPIF and "split('-')" not in KPIF)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(e) THE DECISION ITSELF, driven — the live shape and every edge of it")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
EXEC, FEED = kf.BOOSTAPP_BASIS_EXEC, kf.BOOSTAPP_BASIS_FEED
LIVE = [{"period": p, "kpi_boostapp_basis": None} for p in
        ("March 2026", "April 2026", "May 2026", "June 2026", "July 2026", "August 2026")]
LIVE += [{"period": "September 2026", "kpi_boostapp_basis": EXEC},
         {"period": "October 2026", "kpi_boostapp_basis": None}]      # …and no November row

ok("e1 September — the month the ruling was declared in — is on the ruling",
   kf.basis_in_force(LIVE, "September 2026")["basis"] == EXEC)
ok("e2 THE DEFECT: October (NULL row) and November (no row) are on the ruling too",
   kf.basis_in_force(LIVE, "October 2026")["basis"] == EXEC
   and kf.basis_in_force(LIVE, "November 2026")["basis"] == EXEC)
ok("e3 …and so is a month nobody has reached yet",
   kf.basis_in_force(LIVE, "June 2027")["basis"] == EXEC)
ok("e4 NOTHING IS RE-SCORED BACKWARDS — every month before the declaration keeps the pre-ruling basis",
   all(kf.basis_in_force(LIVE, p)["basis"] == FEED
       for p in ("March 2026", "July 2026", "August 2026")))
ok("e5 the period that declared it is reported, so a surface can say where the basis came from",
   kf.basis_in_force(LIVE, "November 2026")["declared_in"] == "September 2026"
   and kf.basis_in_force(LIVE, "March 2026")["declared_in"] is None)
ok("e6 a blank column is NOT a declaration of the feed basis — that is the defect wearing the "
   "opposite hat",
   kf.basis_in_force(LIVE + [{"period": "November 2026", "kpi_boostapp_basis": ""}],
                     "November 2026")["basis"] == EXEC)
ok("e7 going BACK to the feed basis is itself a declaration, and carries forward",
   kf.basis_in_force(LIVE + [{"period": "November 2026", "kpi_boostapp_basis": FEED}],
                     "February 2027")["basis"] == FEED)
_typo = kf.basis_in_force(LIVE + [{"period": "November 2026",
                                   "kpi_boostapp_basis": "exec_new_activation"}], "November 2026")
ok("e8 a typo is REPORTED rather than obeyed, and does not displace the policy in force",
   _typo["basis"] == EXEC and ("November 2026", "exec_new_activation") in _typo["ignored"])
ok("e9 both period spellings are the same month",
   kf.basis_in_force([{"period": "2026-09", "kpi_boostapp_basis": EXEC}],
                     "October 2026")["basis"] == EXEC)
ok("e10 a row whose period cannot be read can never be the latest declaration",
   kf.basis_in_force(LIVE + [{"period": "whenever", "kpi_boostapp_basis": FEED}],
                     "November 2026")["basis"] == EXEC)
ok("e11 row ORDER cannot decide the answer",
   kf.basis_in_force(list(reversed(LIVE)), "November 2026")["basis"] == EXEC)
ok("e12 nothing declared is the pre-ruling default, on every empty shape, and never raises",
   all(kf.basis_in_force(r, "October 2026")["basis"] == FEED
       for r in (None, [], [{}], [{"period": "October 2026"}])))
ok("e13 every basis it can return is one the engine knows",
   all(kf.basis_in_force(LIVE, p)["basis"] in kf.BOOSTAPP_BASES
       for p in ("March 2026", "September 2026", "November 2026", "", None)))
_rows = [dict(r) for r in LIVE]
_before = [dict(r) for r in _rows]
kf.basis_in_force(_rows, "November 2026")
ok("e14 PURE — it never mutates the rows it is handed", _rows == _before)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(f) NEGATIVE CONTROLS — each shown to fire")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def fires(label, cond):
    """`cond` is what the check above would evaluate on a SABOTAGED tree: it must be False."""
    ok("(f) %s → RED" % label, not cond)


fires("the engine going back to the single-row read",
      "_kpi_failing.basis_in_force(" in FN.replace("_kpi_failing.basis_in_force(",
                                                   "_kpi_failing.resolve_boostapp_basis("))
_SABOTAGED = GATHER.replace("fetch('payout_config')",
                            "fetch('payout_config', {'period': _pvariants(period)})")
fires("the gathering period-filtering the declarations",
      (re.search(r"'boostapp_basis_declarations':\s*fetch\('payout_config'\)", _SABOTAGED) is not None
       or (re.search(r"'boostapp_basis_declarations':\s*cfg_rows", _SABOTAGED) is not None
           and UNFILTERED_READ.search(_SABOTAGED) is not None)))
fires("the gathering dropping the declarations altogether",
      "'boostapp_basis_declarations':" in GATHER.replace("'boostapp_basis_declarations':", "'x':"))
fires("a second module walking the rows itself",
      not SECOND_SORT.search("latest = max(payout_config_rows, key=lambda r: r['period'])"))
fires("the home growing its own month table",
      not re.search(r"['\"](?:september)['\"]", KPIF + "\n_MONTHS = {'september': 9}", re.I))
fires("a blank column read as a declaration of the feed basis",
      kf.basis_in_force([{"period": "September 2026", "kpi_boostapp_basis": EXEC},
                         {"period": "October 2026", "kpi_boostapp_basis": None}],
                        "October 2026")["basis"] == FEED)
fires("a declaration leaking BACKWARDS onto a closed month",
      kf.basis_in_force(LIVE, "July 2026")["basis"] == EXEC)
fires("a typo being obeyed",
      kf.basis_in_force([{"period": "October 2026", "kpi_boostapp_basis": "exec_new_activation"}],
                        "October 2026")["basis"] == "exec_new_activation")
# the controls above are not vacuous: the unmodified tree is green
ok("(f) the unmodified tree is GREEN (the controls are not vacuous)", F == 0, "%d failed" % F)

print("\n%d passed, %d failed" % (P, F))
if F:
    sys.exit(1)
print("OK — one home for which Ready App basis is in force; a declared policy stands until it is "
      "changed, and no closed month is re-scored.")
