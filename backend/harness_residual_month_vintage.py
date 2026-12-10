"""A RESIDUAL MONTH PULLED BEFORE THE MONTH ENDED SAYS SO — DB-free, drives the real functions.

OWNER REPORT 2026-12-10: *"Mi is not showing accuratley for october check and fix, also eteh finance
dash boad shows the loss of 28000 instead of 0000 in p&l"*. Index §19.28b.

MEASURED LIVE (read-only, house org) before a line was written. The per-subscriber rate is the same
in every month — about $4.97 — and what moves is how many subscribers had been evaluated when the
carrier's residual report was pulled:

    month       pulled    subscribers paying       MI total
    September   30 Sep    26,513 of 46,047 (58%)   132,368.44
    October      9 Oct     6,991 of 45,510 (15%)    34,766.13   <-- 22 days short, ~94k understated
    November    30 Nov    25,825 of 46,099 (56%)   130,054.91

Across the year the DAY the file was pulled predicts the total almost exactly: June (23rd) 83,221,
July (8th) 23,156, August (24th) 83,860, against ~128,000 for every month pulled after its own month
closed. October's row COUNT was normal — 38,519 of 45,510 rows simply carried a zero payout.

***A MONTH-TO-DATE FEED FILED UNDER A MONTH IS FROZEN AT WHATEVER DAY IT WAS PULLED, AND THE DAY IT
WAS PULLED IS ALREADY ON THE ROW.*** §19.28 built that mechanism for the two DLAR grains after the
owner's 2026-09-26 defect. The residual feed is the THIRD feed with exactly the same contract and
never got it. EXTENDED, NOT FORKED: the fold moved to its own PURE leaf (`feed_vintage`) because
`dlar_sweep` imports `requests` and BeautifulSoup, which is the whole reason the DB-free GP
calculator could not reach it.

WHAT THIS SECTION LOCKS, and why each check exists rather than being obvious:
  §J1-J4   the three outcomes stay distinct — whole / short by N / cannot tell. Collapsing "cannot
           tell" into either of the others is how a provisional month reads as a finalised one.
  §J5-J7   ONE HOME: `dlar_sweep` DEREFERENCES the leaf and holds no second copy of the fold, and
           the leaf stays import-free so a calculator can read it.
  §J8-J11  the GP report publishes it, the figure does not move, and the note may only speak for
           the producer its evidence is about — the MI column has TWO producers and only one has a
           pull date. The first draft told LuxeLink "MI is 0.00 because nothing was read" over a
           real $39,714.75 of master-agent residual: caught by measuring the other tenants.
  §J12-J14 the READ selects the pull date, which is where this fix nearly died silently: the unit
           tests passed on fixtures that carried `created_at` while production's GP read selected
           three columns and not that one, so the vintage answered "cannot be stated" on every
           month on every tenant.
  §J15-J17 ON THE SCREEN. A figure that exists only in the payload has not been delivered.
  §J18     the negative control — the sweep can go red.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# THE ONE HOME for "the code of a Python source, without its comments and strings" (§CORE-32,
# `harnesslib.py_code_only`). A private tokenize loop here was BLIND TO f-STRINGS — PEP 701 made an
# f-string stop being one STRING token, so on 3.12+ its fragments survive as code while CI's 3.11
# strips them, and `harness_py_string_reader_lock` fails the build for exactly that. A lock must read
# CODE and not the prose that explains the defect, and every file here quotes the rule it broke.
import harnesslib as _hl  # noqa: E402

code_only = _hl.py_code_only

# `dlar_sweep` is DELIBERATELY NOT IMPORTED. It pulls in `requests` and BeautifulSoup — which is the
# very reason the vintage family was carved out of it — so importing it here would make this lock
# need a dependency install, and `harness_ci_pipefail_lock` fails the build for exactly that. The
# claims about that module (§J5, §J6) are SOURCE-TEXT claims and are stronger read than executed: a
# passing `dlar_sweep.rows_vintage(...)` call proves the name resolves, not that there is one home.
from app.modules.commcalc import gp_report                 # noqa: E402

# A LOCK MUST FAIL, NOT RAISE. An ImportError tells a reader the subject is broken without telling
# them WHICH claim failed, and a traceback is not a verdict. So the subject is imported defensively
# and its absence is reported as §J0 — the one check whose failure explains every other.
try:
    from app.modules.commcalc import feed_vintage as fv    # noqa: E402
except Exception as _e:                                    # pragma: no cover - the red path
    fv = None
    _FV_IMPORT_ERROR = str(_e)
else:
    _FV_IMPORT_ERROR = ""

CHECKS = []


def ok(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"   [{detail}]" if detail and not cond else ""))


def section(t):
    print(f"\n── {t} " + "─" * max(0, 92 - len(t)))


def src(rel):
    return open(os.path.join(HERE, rel), encoding="utf-8", errors="replace").read()


try:
    FV = src("app/modules/commcalc/feed_vintage.py")
except Exception:
    FV = ""
DS = src("app/modules/commcalc/dlar_sweep.py")
GP = src("app/modules/commcalc/gp_report.py")
ROUTER = src("app/modules/commcalc/router.py")

STORE_MAP = [{"store_address": "1 S 60th street", "store_code": "B-60TH", "is_active": True,
              "salesforce_id": "SF-1"}]


def mi_row(created_at, payout=0.0):
    return {"salesforce_id": "SF-1", "created_at": created_at,
            "actual_mi_payout": payout, "actual_atu_payout": 0.0}


def gp(mi_rows, period="October 2026", ma_mi=0.0):
    kw = {}
    if ma_mi:
        kw["ma_income"] = {"by_store": {"1 S 60th street": {
            "comm": 0.0, "mdf": 0.0, "mi": ma_mi, "atu": 0.0, "unmapped": 0.0}}}
    return gp_report.calc_gp_report(
        sales=[], pay_detail=[], mi_rows=mi_rows, rep_commissions=[], expenses=[], catalog=[],
        store_mapping=STORE_MAP, period=period, **kw)["totals"]


# ── §J0  THE SUBJECT EXISTS ──────────────────────────────────────────────────────────────────────
section("§J (subject)  the one home for a month-to-date feed's vintage")

ok("J0 `app/modules/commcalc/feed_vintage` is importable and PURE — the one home for \"as of when "
   "was this slice true\". Every check below is about it, so its absence is reported here rather "
   "than as a traceback that names no claim",
   fv is not None and FV != "", _FV_IMPORT_ERROR or "module file not found")

if fv is None:
    print("\n" + "=" * 96)
    print(f"  {len(CHECKS) - 1} passed, 1 failed")
    print("FAILED:\n  - J0 the subject module is absent, so nothing below could be asked")
    sys.exit(1)


# ── §J1-J4  THE THREE OUTCOMES STAY DISTINCT ─────────────────────────────────────────────────────
section("§J (derive)  whole / short by N / cannot tell — three answers, never two")

_oct = fv.rows_vintage("October 2026", [mi_row("2026-10-09T10:05:17+00:00", 4.97)])
ok("J1 a slice pulled INSIDE its own month is not complete, and says how many days short "
   "(the live October shape: pulled the 9th of a 31-day month)",
   _oct["complete"] is False and _oct["days_short"] == 22 and _oct["as_of"] == "2026-10-09",
   str(_oct))

_nov = fv.rows_vintage("November 2026", [mi_row("2026-11-30T11:07:35+00:00", 5.04)])
ok("J2 a slice pulled on the month's last day IS complete — the months that look right are the "
   "ones pulled at month end, and the lock must not call them short",
   _nov["complete"] is True and _nov["days_short"] == 0, str(_nov))

_empty = fv.rows_vintage("October 2026", [])
ok("J3 an EMPTY slice is `complete: None` — absent, never assumed. No rows is not a finalised "
   "month, and a figure of 0.00 off no rows means nothing was READ",
   _empty["complete"] is None and _empty["rows"] == 0 and _empty["basis"] == "no_rows", str(_empty))

_undated = fv.rows_vintage("October 2026", [{"actual_mi_payout": 1.0}])
ok("J4 rows with NO readable date are `complete: None` too, and are NOT folded into either of the "
   "other two answers — the engine does not know, and a guess here is the defect being fixed",
   _undated["complete"] is None and _undated["rows"] == 1, str(_undated))

_mixed = fv.rows_vintage("October 2026", [{"created_at": "2026-10-31T00:00:00+00:00"},
                                          {"created_at": "2026-10-09T00:00:00+00:00"}])
ok("J4b the OLDEST pull in a slice governs it — a slice is only as current as its stalest row",
   _mixed["as_of"] == "2026-10-09" and _mixed["complete"] is False, str(_mixed))

_late = fv.rows_vintage("October 2026", [{"created_at": "2026-11-04T00:00:00+00:00"}])
ok("J4c a pull AFTER the month closed covers the whole month, and says the inference is an upper "
   "bound rather than a recorded as-of date",
   _late["complete"] is True and _late["upper_bound"] is True, str(_late))

# ── §J5-J7  ONE HOME ─────────────────────────────────────────────────────────────────────────────
section("§J (one home)  the fold has one definition, in a leaf a calculator can import")

_ds_code = code_only(DS)
ok("J5 `dlar_sweep` DEREFERENCES the leaf and defines none of the vintage family itself — a second "
   "copy of 'the oldest pull governs' is the §19.18 divergence this repo keeps paying for",
   # TOKENS, NOT SOURCE TEXT. `code_only` joins tokens with newlines, so an anchored `^name = ...$`
   # can never match and the check would be red for the wrong reason; matching the RAW file instead
   # would match the comment that EXPLAINS the dereference. (§58.8 learned this the same way.)
   all(re.search(r"\b%s\s*=\s*_fv\s*\.\s*%s\b" % (n, n), _ds_code) for n in
       ("as_of_date", "vintage", "vintage_of_row", "rows_vintage"))
   and not re.search(r"\bdef\s+(?:vintage|vintage_of_row|rows_vintage|as_of_date)\s*\(", _ds_code))

ok("J6 `slice_vintage` (the DLAR pair) reads the shared fold rather than inlining it — it is the "
   "caller the fold was extracted FROM, so it is the one most likely to drift back",
   re.search(r"\brows_vintage\s*\(\s*period\s*,\s*rows\s*\)", _ds_code)
   # …and holds no second copy of the fold: the shared one is the only place a row's vintage is
   # compared against another row's. A `vintage_of_row` call inside a loop here would BE the copy.
   and not re.search(r"\bvintage_of_row\s*\(", _ds_code))

_fv_imports = re.findall(r"^\s*(?:from|import)\s+(\S+)", FV, re.M)
ok("J7 the leaf is IMPORT-FREE of the app (stdlib only) — the reason it exists is that the DB-free "
   "GP calculator could not import a module carrying `requests` and BeautifulSoup",
   all(not m.startswith("app") and m not in ("requests", "bs4") for m in _fv_imports),
   str(_fv_imports))

# ── §J8-J11  THE GP REPORT PUBLISHES IT, AND SPEAKS ONLY FOR ITS OWN PRODUCER ────────────────────
section("§J (publish)  the figure says what it rests on, and claims nothing it cannot see")

_t = gp([mi_row("2026-10-09T10:05:17+00:00", 4.97), mi_row("2026-10-09T10:05:30+00:00", 0.0)])
ok("J8 the GP totals publish the residual slice's vintage with the rows that actually paid — the "
   "count is the evidence a reader needs, because the row TOTAL looked normal all along",
   _t["mi_vintage"]["complete"] is False and _t["mi_vintage"]["days_short"] == 22
   and _t["mi_vintage"]["rows"] == 2 and _t["mi_vintage"]["rows_with_a_payout"] == 1,
   str(_t.get("mi_vintage")))

ok("J9 the note on a provisional month says PROVISIONAL and UNDERSTATED, names the pull date and "
   "the days short — 'short' alone does not tell a reader which way the money moved",
   all(w in _t["mi_note"].lower() for w in ("provisional", "understated", "2026-10-09", "22"))
   and "upper bound" in _t["mi_note"].lower(), _t["mi_note"][:140])

_final = gp([mi_row("2026-10-31T10:00:00+00:00", 5.01)])
ok("J10 a whole month gets its own sentence and is never called provisional — an all-clear is an "
   "answer worth reading on a figure that was wrong in silence for three months",
   "final" in _final["mi_note"].lower() and "provisional" not in _final["mi_note"].lower(),
   _final["mi_note"][:120])

# THE MI COLUMN HAS TWO PRODUCERS. Found by measuring the other tenants, not by reasoning.
_lux = gp([], ma_mi=39714.75)
ok("J11 an EMPTY residual slice over real master-agent MI never claims the figure is zero — the "
   "first draft printed 'MI is 0.00 because nothing was read' over LuxeLink's real 39,714.75",
   round(_lux["mi"], 2) == 39714.75
   and "master-agent residual income" in _lux["mi_note"]
   and "nothing in this figure comes from the residual feed" in _lux["mi_note"],
   _lux["mi_note"][:160])

_both = gp([mi_row("2026-10-09T10:05:17+00:00", 10.0)], ma_mi=25.0)
_p = _both["mi_by_producer"]
ok("J11b the two producers are ADDENDS of the published column and add to it exactly — a dict "
   "mixing addends with views of the same money prints the headline figure twice (§58.8's lesson)",
   round(_p["residual_feed"] + _p["ma_carrier_income"], 2) == round(_both["mi"], 2)
   and round(_p["ma_carrier_income"], 2) == 25.00 and round(_p["residual_feed"], 2) == 10.00,
   str(_p))

ok("J11c the provisional sentence names the FEED's half, not the whole column — the vintage is "
   "evidence about one producer and may not be stated over the other",
   "residual feed's 10.00" in _both["mi_note"]
   and "25.00 is master-agent residual income" in _both["mi_note"], _both["mi_note"][:160])

ok("J11d no master-agent money means no sentence about it — a breakdown naming a producer that "
   "contributed nothing is noise over the one that did",
   "master-agent" not in _final["mi_note"])

# NO MONEY MOVES. This whole change is a sentence beside a figure, not a new figure.
_before = gp([mi_row("2026-10-09T10:05:17+00:00", 4.97), mi_row("2026-10-09T10:05:30+00:00", 1.03)])
ok("J11e the MI figure itself is untouched — correcting the number needs the file re-pulled from "
   "the carrier, and a report may never paper over a short feed by estimating what it would hold",
   round(_before["mi"], 2) == 6.00, str(round(_before["mi"], 2)))

_gp_code = code_only(GP)
ok("J11f the accumulation of master-agent MI happens in BOTH places such a cell reaches a row — "
   "the §58.8 review found the single-branch version reading 0.00 for exactly the tenant shape "
   "whose whole column comes from the other branch",
   len(re.findall(r"_ma_mi\s*\[\s*0\s*\]\s*\+=", _gp_code)) >= 2,
   str(len(re.findall(r"_ma_mi\s*\[\s*0\s*\]\s*\+=", _gp_code))))

ok("J11g the GP report DEREFERENCES the leaf and asks the question nowhere itself",
   re.search(r"_fv\s*\.\s*rows_vintage\s*\(", _gp_code)
   and not re.search(r"^def\s+rows_vintage", _gp_code, re.M))

# ── §J12-J14  THE READ SELECTS THE PULL DATE ─────────────────────────────────────────────────────
section("§J (read)  the column the whole mechanism depends on is actually selected")

# WHERE THIS FIX NEARLY DIED SILENTLY. The GP page's read selects a NAMED column list, not `*`. With
# `created_at` missing from it the vintage answered "cannot be stated" for every month on every
# tenant while 18 unit tests passed, because every fixture carried the column. The only thing that
# caught it was measuring production. A mechanism whose input is not selected is not wired.
_mi_sel = re.search(r"_mi_cols\s*=\s*_ct\.select_list\(\s*\(([^)]*)\)", ROUTER)
ok("J12 the GP report's residual read SELECTS `created_at` — without it the pull date is absent "
   "and every month reads 'cannot be stated' while every unit test still passes",
   bool(_mi_sel) and "created_at" in (_mi_sel.group(1) if _mi_sel else ""),
   (_mi_sel.group(1) if _mi_sel else "no _mi_cols found"))

ok("J13 the money columns are still selected beside it — a lock that only checks the new column "
   "would pass over a read that lost the figure it qualifies",
   bool(_mi_sel) and all(c in _mi_sel.group(1) for c in
                         ("salesforce_id", "actual_mi_payout", "actual_atu_payout")),
   (_mi_sel.group(1) if _mi_sel else ""))

ok("J14 the pull date is reported as an UPPER BOUND, because this feed carries no as-of date of "
   "its own — back-filling one would manufacture the very kind of fact §19.28 removed",
   _t["mi_vintage"]["basis"] == "write_date" and _t["mi_vintage"]["upper_bound"] is True,
   str(_t["mi_vintage"].get("basis")))

# ── §J15-J17  ON THE SCREEN ──────────────────────────────────────────────────────────────────────
section("§J (screen)  a figure that exists only in the payload has not been delivered")

GP_PAGE = open(os.path.join(HERE, "..", "frontend", "src", "app", "(platform)",
                            "commcalc", "gp", "page.tsx"), encoding="utf-8",
               errors="replace").read()

_PUBLISHED = ("mi_vintage", "mi_by_producer", "mi_note")
_missing = [k for k in _PUBLISHED if k not in GP_PAGE]
ok("J15 every key this section publishes is READ by the Gross Profit page — a key the page stops "
   "reading is a caveat that has silently stopped being delivered",
   not _missing, str(_missing))

# DECLARED-SET EQUALITY, never a count (§CORE-10): a subject that leaves a derived set takes its own
# assertions with it and a size bound still passes.
_published_by_engine = set(re.findall(r"totals\['(mi_vintage|mi_by_producer|mi_note)'\]\s*=", GP))
ok("J16 the page's pinned set EQUALS what the engine publishes — stated as a set so a new key "
   "cannot be published to nobody, and a removed one cannot leave a stale pin passing",
   _published_by_engine == set(_PUBLISHED),
   "engine=%s pinned=%s" % (sorted(_published_by_engine), sorted(_PUBLISHED)))

ok("J17 the page QUOTES the server's fold and re-derives nothing — a pull DATE is not a column of "
   "any store row, so a page that tried would have to invent it",
   "miSrv.mi_vintage" in GP_PAGE
   and re.search(r"miVin\.complete\s*===\s*false", GP_PAGE)
   and not re.search(r"(?:reduce|sum)\([^)]*mi_vintage", GP_PAGE))

ok("J17b the warning is gated on `complete === false` ALONE, never on the dollar figure — a "
   "provisional month looks exactly like a quiet one on the number, which is why this exists; and "
   "`null` is 'cannot tell', which is neither a warning nor an all-clear",
   re.search(r"miProvisional:\s*boolean\s*=\s*miVin\.complete\s*===\s*false", GP_PAGE))

# NO DATABASE OR HOSTING NAME IN RENDERED COPY (§19.38). The infra-names lock reds the build for
# this and its log is 300+ harnesses long, so the cheap check belongs here too.
_rendered = re.findall(r">([^<>{}]{8,})<", GP_PAGE)
_infra = [t for t in _rendered if re.search(r"\braw_mi\b|commcalc\.|storeops\.|supabase", t, re.I)]
ok("J17c no database name reaches rendered copy — say which carrier report the answer came from, "
   "never what it is stored in (§19.38 red PR #878 for exactly this)",
   not _infra, str(_infra[:2]))

# ── §J18  THE NEGATIVE CONTROL ───────────────────────────────────────────────────────────────────
section("§J (control)  this sweep can go red")

ok("J18 the sweep is capable of failing — a lock that cannot go red is decoration. Asserting the "
   "October fixture is COMPLETE must fail, because it was pulled on the 9th",
   fv.rows_vintage("October 2026", [mi_row("2026-10-09T00:00:00+00:00", 1.0)])["complete"] is not True)

ok("J18b and the fixture really does disagree with the finalised one, so §J1/§J2 cannot both pass "
   "vacuously off one shape",
   fv.rows_vintage("October 2026", [mi_row("2026-10-09T00:00:00+00:00", 1.0)])["complete"]
   is not fv.rows_vintage("October 2026", [mi_row("2026-10-31T00:00:00+00:00", 1.0)])["complete"])


print("\n" + "=" * 96)
bad = [n for n, o, _d in CHECKS if not o]
print(f"  {len(CHECKS) - len(bad)} passed, {len(bad)} failed")
if bad:
    print("FAILED:")
    for n in bad:
        print("  - " + n)
    sys.exit(1)
print("A RESIDUAL MONTH PULLED BEFORE THE MONTH ENDED SAYS SO — all green")
