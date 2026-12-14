// ── PROOF: a commission plan's DATE WINDOW is not its switch (src/lib/plan-window.ts) ─────────────
//
// OWNER-REPORTED 2026-12-14: *"i was just cheking the active comision structure it has a double
// dipping for sales reps, there shoudl be only one plan - LuxeLink Performance Plan … These are
// discontinued - NY / Luxelink Comp and Total Employee Comp Chicago"*.
//
// Measured live that day on LuxeLink (org 854f6d7b-…), and the rows below ARE those rows:
//   LuxeLink Performance Plan     is_active true, effective_from 2026-12-01, no end
//   NY / Luxelink Comp            is_active true, effective_to   2026-11-30
//   Total Employee Comp Chicago   is_active true, effective_to   2026-11-30
//   Total Comp DM / Sales manager is_active true, NO window at all (undated on purpose)
// The pay engine was already right — `router._resolve_plan_by_rep` for December 2026 put 35 reps on
// the new plan and 0 on either retired plan. What was wrong was every surface that SHOWED a plan:
// all of them asked `is_active`, and OWNER DIRECTIVE 2026-11-30 (ruling 4) requires a retired plan to
// stay switched ON so its accrued multi-month installments pay to term. So the better a tenant
// follows the cutover procedure, the more certainly its screens show retired plans as live.
//
//   A  the three states, and the control that one is not the other
//   B  the window is INCLUSIVE at both ends, like commission_engine.plan_governs_date
//   C  an undated plan governs every date — the manager plans depend on this
//   D  a malformed date is NO BOUND, never a silent exclusion
//   E  plansInForce is the honest "which plans are active"
//   F  the page reads the one home and keeps no second copy
//
// This drives the REAL shipped module (see ts_import.mjs for why there is no re-implementation).
// Run: node prove_plan_window.mjs
import { readFileSync } from 'node:fs'
import { importSrc } from './ts_import.mjs'

const W = await importSrc('@/lib/plan-window')

let pass = 0, fail = 0
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b)
function ok(name, cond) { if (cond) pass++; else { fail++; console.log('  FAIL:', name) } }

const NEW = { name: 'LuxeLink Performance Plan', is_active: true, effective_from: '2026-12-01', effective_to: null }
const NY = { name: 'NY / Luxelink Comp', is_active: true, effective_from: null, effective_to: '2026-11-30' }
const CHI = { name: 'Total Employee Comp Chicago', is_active: true, effective_from: null, effective_to: '2026-11-30' }
const DM = { name: 'Total Comp DM', is_active: true, effective_from: null, effective_to: null }
const PAUSED = { name: 'Paused plan', is_active: false, effective_from: null, effective_to: null }
const LIVE = [NEW, NY, CHI, DM, PAUSED]

// ── A. the three states ──────────────────────────────────────────────────────────────────────────
ok('A1 a plan dated out is `ended`, not `off`', W.planWindow(CHI, '2026-12-14').state === 'ended')
ok('A2 and it is NOT in force', W.planWindow(CHI, '2026-12-14').inForce === false)
ok('A3 its badge names the day it stopped', W.planWindow(CHI, '2026-12-14').label === 'ended 2026-11-30')
ok('A4 its sentence says the accrued months still arrive',
  /still paid out under it/.test(W.planWindow(CHI, '2026-12-14').detail))
// ★ THE CONTROL THAT MATTERS AS MUCH AS THE FIX: the SAME plan, asked about NOVEMBER, is live. A
// reading that always calls the old plan retired would pass A1–A4 and be just as wrong.
ok('A5 the same plan asked about November is live', W.planWindow(CHI, '2026-11-15').state === 'live')
ok('A5b and in force', W.planWindow(CHI, '2026-11-15').inForce === true)
ok('A6 the new plan has not started in November', W.planWindow(NEW, '2026-11-15').state === 'not_started')
ok('A6b and its badge names its start day', W.planWindow(NEW, '2026-11-15').label === 'starts 2026-12-01')
ok('A7 the new plan is live in December', W.planWindow(NEW, '2026-12-14').inForce === true)
ok('A8 a plan switched off INSIDE its window reads `off`, not `ended`',
  W.planWindow(PAUSED, '2026-12-14').state === 'off')
// ★ DATE BEFORE SWITCH, deliberately: a retired plan is left switched ON, so "ended" is the fact.
ok('A9 a plan both dated out AND switched off reports the DATE',
  W.planWindow({ ...CHI, is_active: false }, '2026-12-14').state === 'ended')
ok('A10 a live plan says nothing — no badge on a plan that simply pays',
  W.planWindow(NEW, '2026-12-14').label === '' && W.planWindow(NEW, '2026-12-14').detail === '')

// ── B. inclusive at both ends (matches commission_engine.plan_governs_date) ───────────────────────
ok('B1 the last day of the window is INSIDE it', W.planWindow(CHI, '2026-11-30').inForce === true)
ok('B2 the day after is outside', W.planWindow(CHI, '2026-12-01').inForce === false)
ok('B3 the first day of the window is INSIDE it', W.planWindow(NEW, '2026-12-01').inForce === true)
ok('B4 the day before is outside', W.planWindow(NEW, '2026-11-30').inForce === false)

// ── C. an undated plan governs every date ────────────────────────────────────────────────────────
// `Total Comp DM` and `Total Comp Sales manager` are undated ON PURPOSE — dating them would drop
// their managers onto the rep plan through its default-scope assignment.
ok('C1 undated, December', W.planWindow(DM, '2026-12-14').inForce === true)
ok('C2 undated, a year earlier', W.planWindow(DM, '2025-01-01').inForce === true)
ok('C3 undated, a year later', W.planWindow(DM, '2027-12-31').inForce === true)

// ── D. a malformed date is NO BOUND ──────────────────────────────────────────────────────────────
// Refusing to show a plan because a config string was malformed is the silent cut this area exists
// to refuse — `plan_governs_date` treats an unparseable date the same way.
ok('D1 a malformed effective_to does not retire the plan',
  W.planWindow({ ...CHI, effective_to: 'last November' }, '2026-12-14').inForce === true)
ok('D2 a malformed as_of asks no dated question at all',
  W.planWindow(CHI, 'whenever').inForce === true)
ok('D3 an ISO timestamp is read as its day',
  W.planWindow(CHI, '2026-12-01T09:30:00Z').inForce === false)
ok('D4 todayISO is a plain ISO day',
  W.todayISO(new Date(2026, 11, 14)) === '2026-12-14')

// ── E. "which plans are active" ──────────────────────────────────────────────────────────────────
ok('E1 December leaves the new plan and the undated manager plan',
  eq(W.plansInForce(LIVE, '2026-12-14').map(p => p.name),
    ['LuxeLink Performance Plan', 'Total Comp DM']))
ok('E2 November leaves the two retired plans and the manager plan',
  eq(W.plansInForce(LIVE, '2026-11-15').map(p => p.name),
    ['NY / Luxelink Comp', 'Total Employee Comp Chicago', 'Total Comp DM']))
ok('E3 no plans at all is an empty list, not a throw', eq(W.plansInForce([], '2026-12-14'), []))

// ── F. THE LOCK: the page reads the one home, and keeps no second copy ───────────────────────────
const PAGE = 'src/app/(platform)/commcalc/commission-plans/page.tsx'
const src = readFileSync(PAGE, 'utf8')
ok('F1 the plans screen imports the one home', /from '@\/lib\/plan-window'/.test(src))
ok('F2 and calls it', /planWindow\(/.test(src))
// A second copy of the comparison on the page would diverge from this module the first time either
// changes. Strip comments first — prose naming the columns is not a copy of the rule (and the
// comment-strip ORDER matters: `//` lines before `/* */` blocks, see comment-strip-order-trap).
const code = src.replace(/^[ \t]*\/\/.*$/gm, '').replace(/\/\*[\s\S]*?\*\//g, '')
ok('F3 the page holds no comparison of its own on a plan date',
  !/effective_(from|to)[^\n]*[<>]/.test(code) && !/[<>][^\n]*effective_(from|to)/.test(code))
// NEGATIVE CONTROL for F3: the same search over a line that DOES compare those columns must fire,
// or F3's `true` proves nothing.
ok('F3b negative control — the same search finds a real comparison',
  /effective_(from|to)[^\n]*[<>]/.test('if (p.effective_to < today) hide()'))

// ── G. THE SECOND LOCK: this module does not re-enter the ROSTER registry's shape ─────────────────
// A plan's `is_active` is its own switch; "is this store / person active" is a different registry
// with its own home (`src/lib/roster-visibility`, index §CORE-45). `harness_roster_visibility` §E
// cannot tell them apart — it matches the SHAPE `is_active !== false` anywhere under src/ — so this
// module reads the default-true flag as a coalesce. If someone writes the comparison back, §E goes
// red in a job that has nothing to do with plans, and the reason will be two files away. Fail here
// instead, where the reason is written down.
const MOD = readFileSync('src/lib/plan-window.ts', 'utf8')
  .replace(/^[ \t]*\/\/.*$/gm, '').replace(/\/\*[\s\S]*?\*\//g, '')
const ROSTER_SHAPE = /is_active\s*(?:!==|===|==|!=)\s*(?:false|true)/
ok('G1 the module compares is_active against no boolean literal', !ROSTER_SHAPE.test(MOD))
ok('G2 and still reads the flag, defaulting an absent one to on',
  /is_active\s*\?\?\s*true/.test(MOD))
// NEGATIVE CONTROL for G1: the shape search must fire on the shape it forbids.
ok('G1b negative control — the shape search finds the forbidden comparison',
  ROSTER_SHAPE.test('const on = plan.is_active !== false'))

console.log(`\n  plan-window proof: ${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
