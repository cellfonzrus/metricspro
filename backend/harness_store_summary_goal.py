#!/usr/bin/env python3
"""PROOF + LOCK for §COMMCALC-94 — the Store Summary reports a goal the TENANT chose, and the rep
row carries that goal too.

Owner, 2026-12-03, within the hour of §COMMCALC-93 going live: *"i addded the tablets to teh target
but it does not appear int eh store target and neifther it gives the emplloye target"*.

MEASURED FIRST, LIVE, BEFORE ANY CODE CHANGED, and the server was already complete. Vzone's
`target_axis` carries `tablets`; `/commcalc/targets/{period}/summary` returns its monthly 70,
today 8.2 and need 70 for store Ave U; `/calendar` carries it per day; `rep_targets` already splits
it by scheduled hours (Mailk 31, Shweta 21, Shakhnozakhon 18, footing to 70 exactly). Nothing on the
server was wrong or missing. TWO TABLES could not print any of it:

  · "Store Summary — Activations & Trending" read `s.categories?.activations` and
    `s.categories?.accessories` BY NAME, with a FIXED list of column headers — so NO declared goal
    has ever been able to appear on it, in ANY tenant: not a tablet, not NY Logistics' drop-offs or
    printing, not one of the fifteen declared categories. Its own title said "Activations", which is
    how it survived §CORE-44's sweep of nine hard-coded category lists: it does not LOOK like one.
  · "Reps at this store" filtered the axis to `source === 'sales_feed'` and then to keys present on
    the per-rep MTD payload, which answers only the four built-ins — so a declared goal had no
    per-rep column even once a measure was named, and the rep target the server had computed for it
    went nowhere. That is the whole of "neither it gives the employee target".

THE CLASS, not the instance: a surface that asks "what is targetable" DEREFERENCES the axis, and a
surface that prints a figure asks the PAYLOAD whether it has one. Neither may hold a category name.
`lib/store-summary.ts` is that one answer for both tables, and for the EXPORT — which read
activations by name too, so a reader who switched the table and exported got a sheet answering a
different question under identical headers.

WHAT THIS LOCKS. §A the one home exists and is pure. §B it names no category. §C both tables and the
export dereference it. §D the retired literals cannot come back. §E a figure the payload lacks is
null and never 0. §F the axis decides which goal opens. §G the rep cell prints a goal with no
achieved figure — the reported half. §H every tenant: nothing here is keyed off house words.

Run: python3 harness_store_summary_goal.py        (DB-free; own CI job)
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harnesslib  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.join(ROOT, 'frontend', 'src', 'lib', 'store-summary.ts')
PAGE = os.path.join(ROOT, 'frontend', 'src', 'app', '(platform)', 'commcalc', 'targets', 'page.tsx')
TEST = os.path.join(ROOT, 'frontend', 'src', 'lib', '__tests__', 'store-summary-goal.test.ts')

FAILED: list[str] = []


def check(tag: str, ok: bool, why: str = '') -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {tag}" + (f" — {why}" if (why and not ok) else ''))
    if not ok:
        FAILED.append(tag)


def read(path: str) -> str:
    with open(path, encoding='utf-8') as fh:
        return fh.read()


for p in (HOME, PAGE, TEST):
    if not os.path.exists(p):
        print(f"FAIL  missing file: {p}")
        sys.exit(1)

HOME_SRC, PAGE_SRC, TEST_SRC = read(HOME), read(PAGE), read(TEST)
# CODE ONLY. These assertions are about what the file DOES; the headers above quote the very
# literals being banned so a reader knows what was fixed, and a lock a truthful comment can break is
# a lock that gets deleted. `js_code_only` strips `/* */` blocks then line-leading `//`.
HOME_CODE, PAGE_CODE = harnesslib.js_code_only(HOME_SRC), harnesslib.js_code_only(PAGE_SRC)

print("§A — ONE HOME, PURE")
check('A1 the module exports the four answers',
      all(f'export function {f}(' in HOME_CODE
          for f in ('summaryGoalOptions', 'defaultSummaryGoal', 'storeGoalCells', 'repGoalCell')),
      'a table would have nothing to dereference')
check('A2 and the per-store rep-goal index',
      'export function repGoalsByName(' in HOME_CODE)
check('A3 pure: no fetch, no api(), no react',
      not any(t in HOME_CODE for t in ('fetch(', "from 'react'", '@/lib/client', 'useState')),
      'a layout fact that needs a browser cannot be proved without one')

print()
print("§B — IT NAMES NO CATEGORY (RULE TWO, and the 2026-10-30 directive)")
# The vocabulary belongs to each tenant's own `closing_count_field_def` rows and to the engine's
# four built-ins. A category word in THIS file would be one tenant's word deciding another's screen.
BANNED = ('activations', 'accessories', 'upgrades', 'byod', 'tablet', 'phone', 'watch',
          'home_internet', 'printing', 'drop_off', 'mailbox', 'postpaid', 'new_line')
for w in BANNED:
    check(f'B:{w} absent from the one home', w not in HOME_CODE.lower(),
          'a default that is really one tenant\'s vocabulary is the per-tenant code RULE TWO bans')

print()
print("§C — BOTH TABLES AND THE EXPORT DEREFERENCE IT")
check('C1 the page imports the home',
      "from '@/lib/store-summary'" in PAGE_CODE)
for fn, n in (('storeGoalCells', 3), ('repGoalCell', 3), ('summaryGoalOptions', 1),
              ('defaultSummaryGoal', 1), ('repGoalsByName', 2)):
    got = PAGE_CODE.count(fn + '(')
    check(f'C:{fn} called at least {n}x on the page', got >= n, f'found {got}')
check('C2 the store row asks for the picked goal\'s cells',
      'storeGoalCells(s, sumGoal)' in PAGE_CODE)
check('C3 the export asks for the SAME cells, so the sheet cannot answer another question',
      PAGE_CODE.count('storeGoalCells(s, sumGoal)') >= 5,
      'the five exported figures must each come from the one home')
check('C4 the export subtitle and header name the picked goal',
      '${goalLabel} & Trending' in PAGE_CODE and '${goalLabel} monthly' in PAGE_CODE)

print()
print("§D — THE RETIRED LITERALS CANNOT COME BACK")
check('D1 no `categories?.activations` read anywhere on the page',
      not re.search(r"categories\s*\??\.\s*activations", PAGE_CODE),
      'this exact expression is the defect the owner reported')
check('D2 no `categories["activations"]` spelling of the same read',
      not re.search(r"categories\s*\??\[\s*['\"]activations['\"]\s*\]", PAGE_CODE))
check('D3 the panel title no longer hard-codes a category',
      'Store Summary — Activations' not in PAGE_CODE)
check('D4 the axis is NOT filtered by `source` to decide which goals get a column',
      not re.search(r"source\s*[!=]==\s*'sales_feed'", PAGE_CODE),
      "a measured goal and a typed goal are both goals; the payload decides what a CELL holds")
check('D5 the opening goal is not a category literal',
      not re.search(r"useState<CatKey>\(\s*'[a-z_]+'\s*\)", PAGE_CODE)
      and not re.search(r"useState<string>\(\s*'(activations|accessories|upgrades|byod)'", PAGE_CODE),
      'a literal default is how this came back the last time')

print()
print("§E — A FIGURE THE PAYLOAD DOES NOT CARRY IS NULL, NEVER ZERO")
# A plausible-looking zero reads as "the store sold none of these", which is the worst possible
# answer and the exact failure mode the 2026-10-30 directive was written about.
import importlib.util  # noqa: E402
check('E1 the home returns `known: false` rather than zeros',
      'known: false' in HOME_CODE and 'monthly: null' in HOME_CODE)
check('E2 the export sends BLANK, not 0, for a goal a store has no figures for',
      PAGE_CODE.count('.monthly ?? \'\'') >= 1 and '?? 0 }' not in
      (PAGE_CODE.split('storeGoalCells(s, sumGoal).monthly')[1].split('},')[0]
       if 'storeGoalCells(s, sumGoal).monthly' in PAGE_CODE else 'x'),
      'a zero in an exported sheet is a claim about the business')
check('E3 the screen prints an em dash for an unknown figure',
      "=== null ? '—'" in PAGE_CODE or "? '—' :" in PAGE_CODE)

print()
print("§F — THE AXIS DECIDES WHICH GOAL OPENS")
check('F1 the opening goal comes from `defaultSummaryGoal(CATS)`',
      'defaultSummaryGoal(CATS)' in PAGE_CODE)
# F2 ASSERTS THE RULE AND THE SHAPE, not one spelling of it. The first version of this pinned
# `has(g) ? g : fallback`, which was an EFFECT syncing the resolved goal into state — and
# `react-hooks/set-state-in-effect` was right to refuse it: a state mirroring a prop is a state that
# can disagree with it. The goal is DERIVED now, so what the lock must hold is (a) a pick the axis no
# longer carries falls back rather than reporting against nothing, and (b) it is derived rather than
# stored, because storing it is how the drift comes back.
check('F2 a pick the axis no longer carries falls back rather than being held',
      re.search(r"CATS\.some\(c => c\.key === picked\)\s*\)\s*\?\s*picked\s*:\s*defaultSummaryGoal",
                PAGE_CODE) is not None,
      'holding a deleted goal type would report against nothing')
check('F2b ...and the reported goal is DERIVED, never synced into state by an effect',
      'const sumGoal = goalOf(' in PAGE_CODE
      and not re.search(r"setSumGoal|setCalCat\(", PAGE_CODE),
      'a state mirroring the axis is a state that can disagree with it')
check('F3 the default is the axis\'s FIRST entry and not a name',
      "(cats || [])[0]?.key" in HOME_CODE)

print()
print("§G — THE REP CELL PRINTS A GOAL THAT HAS NO ACHIEVED FIGURE")
check('G1 the cell distinguishes "no achieved figure" from "achieved zero"',
      'achievedKnown' in HOME_CODE
      and 'raw !== undefined && raw !== null' in HOME_CODE,
      'a rep who sold none and a goal nobody measures per rep are different facts')
check('G2 an unmeasurable share gives a NULL goal, never a goal of 0',
      'num(((goals || {}).targets || {})[key])' in HOME_CODE,
      'a named person with no goal — never a goal of zero (§COMMCALC-93.3)')
check('G3 the rep table shows the person\'s own goal under the figure',
      'goal {show(rc.goal)}' in PAGE_CODE)
check('G4 a column appears when EITHER the payload or the goal answers',
      're' and 'repGoalCell(c.key, r, repGoals[String(r.rep' in PAGE_CODE)

print()
print("§H — EVERY TENANT")
check('H1 the home takes the axis as an ARGUMENT and holds no fallback list',
      'cats: readonly SummaryAxisCat[] | null | undefined' in HOME_CODE
      and 'BUILTIN' not in HOME_CODE,
      'a caller that has not asked the org must not be able to answer')
check('H2 an axis of one declared goal is a complete answer',
      'return [...(cats || [])]' in HOME_CODE,
      'the options ARE the axis — not the axis minus something')
check('H3 the tests assert a tenant whose axis is its OWN declarations',
      "key: 'drop_off'" in TEST_SRC and "'tablets'" in TEST_SRC,
      'cross-tenant shapes must be asserted, not assumed')
check('H4 the tests assert the reported defect itself',
      'goal: 31' in TEST_SRC and 'achievedKnown: false' in TEST_SRC,
      'the regression that reproduces what the owner saw')

print()
print(f"harness_store_summary_goal: {len(FAILED)} failed")
if FAILED:
    for t in FAILED:
        print(f"  ✗ {t}")
    sys.exit(1)
print("all proofs hold")
