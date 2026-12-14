// ── PROOF: the generalized Manager report filter (src/lib/manager-filter.ts) ──────────────────────
//
// OWNER DIRECTIVE 2026-12-14, verbatim: *"i need all sales report under sales report, mtd report,
// finance reports to have another filter by dm/ market manager/ regionL MAAGER , SO GEENRALIZED TO
// MANAGER AND A SELECTED MANAGER WHEN SELECTED should show all thier emmployees under them, so
// logically first search for all reports and then add these to all reports one by one dont leave it
// to chance"*.
//
// The options below are the SHAPE of what was measured live on 2026-12-14 (3 tenants, 13 assigned
// managers with a real span: 19 stores each on the house org, 7–22 on the second tenant), not a
// convenient invention.
//
//   A  the reach is the UNION of the picked managers
//   B  an id nobody offered contributes nothing — a typed URL cannot widen anything
//   C  applying a pick ticks that manager's stores and people
//   D  a store the user had already picked survives IF it is inside the reach, and only then
//   E  clearing the pick clears what the pick put there
//   F  a pick whose reach is EMPTY must empty the report, never fill it
//   G  the control is only offered where it can answer
//   H  the note names the setup step, and agrees with the server's
//
// This drives the REAL shipped module (see ts_import.mjs for why there is no re-implementation).
// Run: node prove_manager_filter.mjs
import { readFileSync } from 'node:fs'
import { importSrc } from './ts_import.mjs'

const M = await importSrc('@/lib/manager-filter')

let pass = 0, fail = 0
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b)
function ok(name, cond) { if (cond) pass++; else { fail++; console.log('  FAIL:', name) } }

const ISMAIL = { id: 'E007', label: 'Ismail', sublabel: 'Market Manager',
  stores: ['B-103', 'B-1115', 'B-117'], reps: ['Ana Lopez', 'Bo Chen'], store_count: 3, rep_count: 2 }
const JANET = { id: 'E189', label: 'Janet Garibay', sublabel: '',
  stores: ['Utica', 'Nostrand'], reps: ['Cy Diaz'], store_count: 2, rep_count: 1 }
const EMPTY = { id: 'E130', label: 'Rajiv', sublabel: 'Admin', stores: [], reps: [] }
const OPTS = [ISMAIL, JANET, EMPTY]
const base = { period: '2026-11', periodTo: '', stores: [], markets: [], reps: [], managers: [], sort: null }

// ── A. THE REACH IS A UNION ───────────────────────────────────────────────────────────────────────
ok('A1 one manager reaches their own stores', eq(M.managerReach(OPTS, ['E007']).stores,
  ['B-103', 'B-1115', 'B-117']))
ok('A2 and their own people', eq(M.managerReach(OPTS, ['E007']).reps, ['Ana Lopez', 'Bo Chen']))
ok('A3 two managers reach the UNION, not the intersection',
  eq(M.managerReach(OPTS, ['E007', 'E189']).stores, ['B-103', 'B-1115', 'B-117', 'Nostrand', 'Utica']))
ok('A4 nothing picked reaches nothing', eq(M.managerReach(OPTS, []).stores, []))
ok('A5 one store counted once however it is spelled',
  eq(M.managerReach([{ id: 'X', label: 'X', stores: ['B-1', 'b-1', ' B-1 '], reps: [] }], ['X']).stores, ['B-1']))

// ── B. AN ID NOBODY OFFERED CANNOT INVENT A STORE ─────────────────────────────────────────────────
// This is what stops a hand-typed filter from widening a bounded caller's report: the browser holds
// only the options the SERVER bounded, so an unknown id resolves to nothing at all.
ok('B1 an unknown manager id reaches nothing', eq(M.managerReach(OPTS, ['E999']).stores, []))
ok('B2 a known id beside an unknown one reaches only the known one',
  eq(M.managerReach(OPTS, ['E189', 'E999']).stores, ['Nostrand', 'Utica']))
ok('B3 no options at all reaches nothing', eq(M.managerReach(undefined, ['E007']).stores, []))

// ── C. THE PICK, APPLIED ──────────────────────────────────────────────────────────────────────────
const picked = M.applyManagerPick(base, OPTS, ['E007'])
ok('C1 the pick is remembered', eq(picked.managers, ['E007']))
ok('C2 the manager’s stores are ticked', eq(picked.stores, ['B-103', 'B-1115', 'B-117']))
ok('C3 the manager’s people are ticked', eq(picked.reps, ['Ana Lopez', 'Bo Chen']))
ok('C4 nothing else about the filter moves', picked.period === '2026-11' && eq(picked.markets, []))

// ── D. A NARROWING THE USER ALREADY MADE ──────────────────────────────────────────────────────────
const narrowed = M.applyManagerPick({ ...base, stores: ['B-1115'] }, OPTS, ['E007'])
ok('D1 a store inside the reach survives the pick', eq(narrowed.stores, ['B-1115']))
const outside = M.applyManagerPick({ ...base, stores: ['Utica'] }, OPTS, ['E007'])
ok('D2 a store OUTSIDE the reach does not — a manager’s report may not show a store they do not manage',
  eq(outside.stores, ['B-103', 'B-1115', 'B-117']))

// ── E. CLEARING ───────────────────────────────────────────────────────────────────────────────────
const cleared = M.applyManagerPick(picked, OPTS, [])
ok('E1 clearing the pick clears the pick', eq(cleared.managers, []))
ok('E2 and clears the stores it put there', eq(cleared.stores, []))
ok('E3 and the people', eq(cleared.reps, []))

// ── F. AN EMPTY REACH EMPTIES THE REPORT ──────────────────────────────────────────────────────────
// The falsy-empty-set trap of core.scope.bounded_markets, in the browser: a manager whose coverage
// the caller may not see must produce an EMPTY report, never the whole company's.
const none = M.applyManagerPick(base, OPTS, ['E130'])
ok('F1 a manager with no visible coverage ticks nothing', eq(none.stores, []) && eq(none.reps, []))
ok('F2 and the report is declared empty rather than unfiltered', M.managerPickIsEmpty(none) === true)
ok('F3 while no pick at all is NOT empty', M.managerPickIsEmpty(base) === false)
ok('F4 and a pick that resolved to stores is not empty', M.managerPickIsEmpty(picked) === false)

// ── G. OFFERED ONLY WHERE IT CAN ANSWER ───────────────────────────────────────────────────────────
ok('G1 a store-grained report can answer', M.managerFilterApplies(true, false) === true)
ok('G2 a person-grained report can answer', M.managerFilterApplies(false, true) === true)
ok('G3 a report with neither cannot, and is not offered the control',
  M.managerFilterApplies(false, false) === false)
// Row judgement for the shared report frame, which has columns rather than declared accessors.
const reach = M.managerReach(OPTS, ['E007'])
ok('G4 a row at one of the manager’s stores is theirs',
  M.rowUnderManager(reach, { store: 'B-1115' }) === true)
ok('G5 a row at another store is not', M.rowUnderManager(reach, { store: 'Utica' }) === false)
ok('G6 a row of one of their people is theirs', M.rowUnderManager(reach, { rep: 'Bo Chen' }) === true)
ok('G7 a row of somebody else’s person is not', M.rowUnderManager(reach, { rep: 'Cy Diaz' }) === false)
ok('G8 case and padding are folded, because one store has several spellings',
  M.rowUnderManager(reach, { store: ' b-1115 ' }) === true)
ok('G9 a row carrying neither is not attributed to a manager',
  M.rowUnderManager(reach, {}) === false)

// ── H. THE NOTE, AND THAT IT AGREES WITH THE SERVER ───────────────────────────────────────────────
// Two copies of a sentence drift. The browser's copy exists because the page must render it without
// a round trip; this check is what keeps it honest.
ok('H1 the note names the setup step', /administrator/i.test(M.NO_MANAGERS_NOTE))
const PY = readFileSync('../backend/app/core/manager_filter.py', 'utf8')
// The server spells the sentence as adjacent Python string literals; join them exactly as Python
// would — concatenate the QUOTED parts and drop everything between them.
const server = [...((PY.match(/COVERAGE_NONE_NOTE = \(([\s\S]*?)\)\n/) || [, ''])[1])
  .matchAll(/"([^"]*)"/g)].map(m => m[1]).join('').replace(/\\u2192/g, '→')
ok('H2 and says the same thing as the server’s', server.trim() === M.NO_MANAGERS_NOTE.trim())
// NEGATIVE CONTROL for H2: the comparison must be able to fail.
ok('H2b negative control — the comparison notices a difference', server.trim() !== 'something else')

// ── I. THE LOCK: no second copy of the reach ──────────────────────────────────────────────────────
// A surface that rebuilds "which stores is this manager over" from the options array would diverge
// from this module the first time either changes. Strip `//` lines BEFORE `/* */` blocks (see
// comment-strip-order-trap: prose containing a `/*` inside a `//` line swallows the rest of the file).
const strip = (s) => s.replace(/^[ \t]*\/\/.*$/gm, '').replace(/\/\*[\s\S]*?\*\//g, '')
for (const f of ['src/components/StandardFilterBar.tsx', 'src/components/ReportShell.tsx']) {
  const code = strip(readFileSync(f, 'utf8'))
  ok(`I1 ${f} dereferences the one home`, /from '@\/lib\/manager-filter'/.test(code))
  ok(`I2 ${f} builds no reach of its own`,
    !/\.stores\s*\)?\s*\.(?:concat|push)\(|managerStores\s*=/.test(code))
}
// NEGATIVE CONTROL for I2.
ok('I2b negative control — the search finds a hand-rolled reach',
  /managerStores\s*=/.test('const managerStores = opts.map(o => o.stores)'))

console.log(`\n  manager-filter proof: ${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
