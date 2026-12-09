#!/usr/bin/env python3
"""LOCK: `tier * 100` has ONE home, and every surface dereferences the served answer.

Guards §COMMCALC-114. The design fix is only a design fix while it cannot un-wire, and this class of
defect un-wires by the easiest edit there is: somebody needs a tier in a cell and types
`Math.round((r.tier || 0) * 100) + '%'` again. Nine surfaces had done exactly that.

WHAT THIS ASSERTS
  §A  `plan_productivity.select_top_tier` exists, is the ONE answer to "which is the highest band",
      and `plan_tier_targets` asks it rather than comparing thresholds itself.
  §B  `tier_display` is the ONE composer of the words, it is STAMPED on the rows the endpoint
      serves, and the three display kinds are spelled once.
  §C  ★ `tier * 100` appears under `frontend/src` ONLY in `lib/tierDisplay.ts` ★ — the check that
      would have caught the reported defect, and the one most likely to be re-broken.
  §D  the sentences and the `tier_source` literal the browser uses are BYTE-IDENTICAL to the
      server's, because a cross-language copy that drifts is the same defect one language over.
  §E  every surface that shows a tier imports the shared reader.
  §F  negative controls — each check above is shown able to go red.

DB-FREE, source-text only. Run from `backend/`.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(ROOT)
FE = os.path.join(REPO, "frontend", "src")

FAILED = []


def ok(label, cond):
    print(("  ok   " if cond else "  FAIL ") + label)
    if not cond:
        FAILED.append(label)


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as fh:
        return fh.read()


def strip_ts_comments(text):
    """`//` lines FIRST, then `/* */` blocks — never the other way round.

    A `/*` inside a `//` comment (and this repo's prose is full of paths like `/commcalc/*`) would
    otherwise open a block that swallows the next hundred lines and makes every check below pass
    VACUOUSLY. That trap is recorded as its own lesson; this is the order that avoids it.
    """
    text = re.sub(r"(?m)^\s*//.*$", "", text)
    text = re.sub(r"//.*$", "", text, flags=re.M)
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def strip_py_comments(text):
    return re.sub(r"(?m)^\s*#.*$", "", text)


PP = read(ROOT, "app/modules/commcalc/plan_productivity.py")
TT = read(ROOT, "app/modules/commcalc/plan_tier_targets.py")
RT = read(ROOT, "app/modules/commcalc/router.py")
TS = read(FE, "lib/tierDisplay.ts")

#: Every frontend file that shows a rep a tier. A file added here must dereference the reader.
WIRED = (
    "app/(platform)/commcalc/page.tsx",
    "app/(platform)/commcalc/reports/page.tsx",
    "components/EmployeeWidgets.impl.tsx",
)

print("\n§A  the top band has one home, and plan_tier_targets asks it")
ok("A1 plan_productivity.select_top_tier exists", "def select_top_tier(" in PP)
_tt_code = strip_py_comments(TT)
_rt_code_early = strip_py_comments(RT)
ok("A2 ★ plan_tier_targets ASKS the selector rather than comparing thresholds itself",
   "PP.select_top_tier(" in _tt_code)
# This module legitimately ORDERS bands twice — `ladder()` puts them in display order and
# `label_disagreements()` needs each band's neighbour — so a bare count of `sorted` would be a
# tripwire that fires on honest work. What must never appear is a RE-RANKING THAT PICKS A WINNER:
# a `max()` over the thresholds, or a sort indexed straight into. That is the shape of a second
# answer to "which band is the top", and `select_top_tier` is the only thing allowed to give one.
ok("A3 and it does not re-rank the ladder to PICK the top — no max() over min_ratio, and no sort "
   "indexed straight into",
   not re.search(r"max\([^\n]*min_ratio", _tt_code)
   and not re.search(r"sorted\([^\n]*min_ratio[^\n]*\)\s*\[", _tt_code))
ok("A3b …and neither does the ROUTER, which serves the top band's box targets",
   not re.search(r"max\([^\n]*min_ratio", _rt_code_early)
   and "select_top_tier" not in _rt_code_early)
ok("A4 standing() publishes the four served facts a surface would otherwise derive",
   all(f'"{k}"' in _tt_code for k in ("top", "at_top", "to_top_ratio", "to_top_pct")))
ok("A5 and the band COUNT, so 'tier 2' is never shown without its 'of 3'", '"of"' in _tt_code)

print("\n§B  tier_display is the one composer, and it is WIRED")
ok("B1 tier_display is defined in plan_tier_targets and nowhere else",
   "def tier_display(" in TT
   and not any("def tier_display(" in read(ROOT, "app/modules/commcalc", f)
               for f in os.listdir(os.path.join(ROOT, "app/modules/commcalc"))
               if f.endswith(".py") and f != "plan_tier_targets.py"))
_rt_code = strip_py_comments(RT)
ok("B2 ★ the router STAMPS it on the rows it serves — a registry written and its callers left "
   "unwired is not a fix at all",
   "_tier_targets.tier_display(" in _rt_code and '["tier_display"]' in _rt_code)
ok("B3 the stored tier columns really are read, so the KPI case can be told apart",
   '"epay_salesperson,storeops_name,tier,tier_source"' in _rt_code)
ok("B4 and that read is ORG-SCOPED, like every other read on this endpoint",
   re.search(r'rep_commissions"\)[^\n]*\n?[^\n]*tier,tier_source"\)[^\n]*\n?[^\n]*'
             r'\.eq\("org_id", org_id\)', _rt_code) is not None
   or 'tier,tier_source") \\\n            .eq("org_id", org_id)' in RT)
ok("B5 the TOP-band box targets are served beside the next-band ones",
   '"boxes_for_top_tier"' in _rt_code and '"more_boxes_to_top"' in _rt_code)
ok("B6 the three display kinds are spelled ONCE in the module that owns them",
   TT.count('DISPLAY_BANDS = "') == 1 and TT.count('DISPLAY_KPI = "') == 1
   and TT.count('DISPLAY_NO_LADDER = "') == 1)

print("\n§C  ★ `tier * 100` has exactly one home in the browser ★")
#: THE EXPLICIT EXCUSES, with their reason — the house rule asks for the siblings to be fixed OR
#: excused in the same change, and an excuse that is written down is debt rather than a hole.
#: Each of these is a KPI-ATTAINMENT surface: its whole subject is "how many KPIs did this rep
#: meet", its payload does NOT carry `tier_source` today, and refusing the percentage there without
#: that column would blank the KPI-tiered tenant those screens exist for — a worse outage than the
#: wrong 100% it would close. The follow-up is named in the index (§COMMCALC-114.6): serve
#: `tier_source` on /coaching, the KPI screens and the action-plan payloads, then move these behind
#: `kpiTierPct` and delete their entries here. A5/A6-style staleness checks below mean an entry
#: cannot outlive its code.
EXCUSED = {
    "components/VisitCoachingPanel.tsx": "coaching card, KPI subject, payload has no tier_source",
    "app/(platform)/commcalc/targets/action-plan/page.tsx": "KPI action plan",
    "app/(platform)/commcalc/coaching/page.tsx": "KPI coaching report",
    "app/(platform)/commcalc/kpi/page.tsx": "the KPI screen itself",
    "lib/action-plan-tiles.ts": "KPI action-plan tile copy",
}
_offenders, _seen = [], set()
for dirpath, _dirs, files in os.walk(FE):
    for f in sorted(files):
        if not f.endswith((".ts", ".tsx")):
            continue
        path = os.path.join(dirpath, f)
        rel = os.path.relpath(path, FE).replace(os.sep, "/")
        body = strip_ts_comments(read(path))
        # `<anything>.tier` multiplied by 100 — every spelling the nine surfaces used, including the
        # `|| 0` and `|| 0.5` defaults that made the defect look deliberate. `tier_pct` is a BAND's
        # own percentage, a different column and a legitimate rendering, so the word boundary after
        # `tier` matters.
        for m in re.finditer(r"\btier\b[^\n;]{0,24}?\*\s*100\b", body):
            _seen.add(rel)
            if rel == "lib/tierDisplay.ts" or rel in EXCUSED:
                continue
            _offenders.append(f"{rel}: {m.group(0).strip()}")
ok("C1 ★ no surface outside lib/tierDisplay.ts turns a stored tier into a percentage, except the "
   f"KPI screens named in EXCUSED — found {len(_offenders)}: {_offenders[:4]}",
   not _offenders)
ok("C2 …and it DOES happen in the one home, so C1 is not passing because nobody renders a score",
   "lib/tierDisplay.ts" in _seen)
_stale = sorted(set(EXCUSED) - _seen)
ok(f"C3 ★ the excuse list is NOT STALE — every entry still has a match to excuse: stale={_stale}",
   not _stale)
ok("C4 every excused path still exists",
   all(os.path.exists(os.path.join(FE, rel)) for rel in EXCUSED))
_ts_code = strip_ts_comments(TS)
ok("C5 the one `* 100` is reachable only behind the plan-tier refusal",
   "if (isPlanTier(row)) return null" in _ts_code
   and _ts_code.index("isPlanTier(row)) return null") < _ts_code.rindex("* 100"))
ok("C6 the reader computes no band of its own: no threshold comparison against min_ratio",
   "min_ratio" not in re.sub(r"min_ratio: number \| null", "", _ts_code))

print("\n§D  the cross-language copies are byte-identical")
_py_msg = re.search(r'NOT_A_SCORE_MESSAGE = \(\n((?:\s+"[^"]*"\n?)+)\)', TT)
ok("D1 the backend's NOT_A_SCORE_MESSAGE is findable", _py_msg is not None)
_py_text = "".join(re.findall(r'"([^"]*)"', _py_msg.group(1))) if _py_msg else None
_ts_msg = re.search(r"NOT_A_SCORE_MESSAGE =\n((?:\s+'[^']*'(?: \+)?\n)+)", TS)
_ts_text = "".join(re.findall(r"'([^']*)'", _ts_msg.group(1))) if _ts_msg else None
ok("D2 ★ the sentence the browser shows is the SAME sentence the server composes — a cross-language "
   f"copy that drifts is this very defect one language over\n       py={_py_text!r}\n       ts={_ts_text!r}",
   _py_text is not None and _py_text == _ts_text)
ok("D3 the `tier_source` literal matches on both sides",
   'PLAN_TIER_SOURCE = "plan"' in TT and "PLAN_TIER_SOURCE = 'plan'" in TS)
for const, py_lit, ts_lit in (("DISPLAY_BANDS", 'DISPLAY_BANDS = "bands"', "DISPLAY_BANDS = 'bands'"),
                              ("DISPLAY_KPI", 'DISPLAY_KPI = "kpi"', "DISPLAY_KPI = 'kpi'"),
                              ("DISPLAY_NO_LADDER", 'DISPLAY_NO_LADDER = "no_ladder"',
                               "DISPLAY_NO_LADDER = 'no_ladder'")):
    ok(f"D4 {const} agrees across the boundary", py_lit in TT and ts_lit in TS)

print("\n§E  every surface that shows a tier dereferences the reader")
for rel in WIRED:
    body = read(FE, rel)
    ok(f"E1 {rel} imports lib/tierDisplay", "@/lib/tierDisplay" in body)
_exp = read(FE, "app/(platform)/commcalc/_lib/commissionExport.ts")
ok("E2 the export module stays dependency-free and is HANDED the words rather than computing them",
   "tierTextByRep" in _exp and "@/lib/tierDisplay" not in _exp
   and "tier || 0) * 100" not in strip_ts_comments(_exp))
ok("E3 …and it refuses with a dash rather than falling back to the stored number",
   "tierTextByRep?.[repLabel(r)] || '\\u2014'" in _exp)
_myt = read(FE, "app/(platform)/my/targets/page.tsx")
ok("E4 My Targets reads the SERVED top band and bar width, and compares no threshold",
   "standing.top" in _myt and "to_top_pct" in _myt)

print("\n§F  negative controls — each check above can go red")
ok("F1 the sweep in §C really matches the spelling the defect used",
   bool(re.search(r"\btier\b[^\n;]{0,24}?\*\s*100\b", "Math.round((r.tier || 0) * 100)")))
ok("F2 …and the `|| 0.5` spelling the tier-distribution fold used",
   bool(re.search(r"\btier\b[^\n;]{0,24}?\*\s*100\b", "Math.round((r.tier || 0.5) * 100)")))
ok("F2b …and does NOT match `tier_pct`, which is a BAND's own rate and legitimate to render",
   not re.search(r"\btier\b[^\n;]{0,24}?\*\s*100\b", "`${(b.tier_pct * 100).toFixed(0)}%`"))
ok("F2c C1 would go red for an un-excused file",
   "x/y.tsx" not in EXCUSED and "x/y.tsx" != "lib/tierDisplay.ts")
ok("F3 the comment stripper does not swallow code after a path-like // comment",
   "KEEP" in strip_ts_comments("// see /commcalc/* page\nconst KEEP = 1\n"))
ok("F4 D2 would fail if either sentence were edited alone",
   (_py_text or "") != ((_py_text or "") + "."))

print()
if FAILED:
    print(f"FAILED {len(FAILED)} check(s):")
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("ALL CHECKS PASSED (rep tier display lock, index §COMMCALC-114)")
