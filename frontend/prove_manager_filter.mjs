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
import { execSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { importSrc } from './ts_import.mjs'

const M = await importSrc('@/lib/manager-filter')

let pass = 0, fail = 0
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b)
function ok(name, cond) { if (cond) pass++; else { fail++; console.log('  FAIL:', name) } }

const ISMAIL = { id: 'E007', label: 'Ismail', sublabel: 'Market Manager',
  stores: ['B-103', 'B-1115', 'B-117'], reps: ['Ana Lopez', 'Bo Chen'], markets: ['NYC'],
  store_count: 3, rep_count: 2 }
const JANET = { id: 'E189', label: 'Janet Garibay', sublabel: '',
  stores: ['Utica', 'Nostrand'], reps: ['Cy Diaz'], markets: ['Brooklyn'],
  store_count: 2, rep_count: 1 }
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
// The period, the sort and everything else the value holds are untouched; `markets` DOES move,
// because a market-grained report has no store column to narrow — see G16.
ok('C4 the period and the rest of the value are untouched', picked.period === '2026-11'
  && picked.sort === null && picked.periodTo === '')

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

// ── G'. A MARKET-GRAINED REPORT IS JUDGED ON MARKETS ──────────────────────────────────────────────
// Several reports carry a market column and NO store column (the P&L by market among them). Judging
// a market cell against store spellings empties every one of them — a filter that silently returns
// nothing is worse than no filter, because the reader believes the zero.
ok('G10 a row in the manager\u2019s market is theirs', M.rowUnderManager(reach, { market: 'NYC' }) === true)
ok('G11 a row in another market is not', M.rowUnderManager(reach, { market: 'Brooklyn' }) === false)
ok('G12 a row with BOTH is judged on the store, the finer fact',
  M.rowUnderManager(reach, { store: 'B-103', market: 'Brooklyn' }) === true)
ok('G13 and a foreign store in the right market is still refused',
  M.rowUnderManager(reach, { store: 'Utica', market: 'NYC' }) === false)
ok('G14 the reach carries the markets', eq(M.managerReach(OPTS, ['E007']).markets, ['NYC']))
ok('G15 two managers union their markets',
  eq(M.managerReach(OPTS, ['E007', 'E189']).markets, ['Brooklyn', 'NYC']))
ok('G16 picking a manager ticks their markets too',
  eq(M.applyManagerPick(base, OPTS, ['E007']).markets, ['NYC']))
ok('G17 a market-grained report can answer the question',
  M.managerFilterApplies(false, false, true) === true)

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
// I3 — the report frame must judge a MARKET cell as a market. A `cols.find(role === 'store')` on a
// report that lists Market first returns the market column, and without the split below the filter
// would compare a market name against store spellings and return nothing at all.
const RS = strip(readFileSync('src/components/ReportShell.tsx', 'utf8'))
ok('I3 the report frame passes a market cell to the one home',
  /rowUnderManager\([\s\S]{0,200}?market:/.test(RS))
ok('I4 and resolves its store column separately from its market column',
  /mgrStoreCol[\s\S]{0,200}?isMarketHeader/.test(RS) && /mgrMarketCol/.test(RS))
ok('I5 the control is offered only where the frame can answer',
  /managerFilterApplies\(/.test(RS))
// NEGATIVE CONTROL for I3/I4.
ok('I3b negative control — the search notices a frame that passes only a store',
  !/rowUnderManager\([\s\S]{0,200}?market:/.test('rowUnderManager(reach, { store: c.get(r) })'))
// NEGATIVE CONTROL for I2.
ok('I2b negative control — the search finds a hand-rolled reach',
  /managerStores\s*=/.test('const managerStores = opts.map(o => o.stores)'))

// ── J. THE REAL SHARED FOLD HONOURS THE PICK ──────────────────────────────────────────────────────
// Driving `src/lib/standard-filters.ts` itself, because that is what every adopting report calls.
const SF = await importSrc('@/lib/standard-filters')
const ROWS = [
  { store: 'B-1115', rep: 'Ana Lopez' },
  { store: 'Utica', rep: 'Cy Diaz' },
]
const ACC = { store: (r) => r.store, rep: (r) => r.rep }
ok('J1 picking a manager narrows the real fold to their rows',
  eq(SF.filterRows(ROWS, M.applyManagerPick(SF.emptyStandardFilter(), OPTS, ['E007']), ACC),
     [ROWS[0]]))
ok('J2 picking the other manager narrows to theirs',
  eq(SF.filterRows(ROWS, M.applyManagerPick(SF.emptyStandardFilter(), OPTS, ['E189']), ACC),
     [ROWS[1]]))
ok('J3 no pick leaves every row', SF.filterRows(ROWS, SF.emptyStandardFilter(), ACC).length === 2)
// THE ONE AN EMPTY SET CANNOT ANSWER ALONE: a manager whose coverage this caller may not see must
// empty the report. Without the guard, `stores: []` narrows nothing and the whole company shows.
ok('J4 a manager with no visible coverage empties the report, never fills it',
  eq(SF.filterRows(ROWS, M.applyManagerPick(SF.emptyStandardFilter(), OPTS, ['E130']), ACC), []))
ok('J5 and the bar reports a filter as active while that is so',
  SF.isStandardFilterActive(M.applyManagerPick(SF.emptyStandardFilter(), OPTS, ['E130'])) === true)
ok('J6 the empty filter declares no managers', eq(SF.emptyStandardFilter().managers, []))

// ── K. THE PICK MUST SURVIVE THE ROUND TRIP THROUGH EVERY ADOPTING PAGE ───────────────────────────
// A page that REBUILDS the filter value from its own two arrays (`{ ...emptyStandardFilter(),
// stores: selStores, markets: selMarkets }`) gives the bar a second, SHORTER memory of the
// reader's pick: the manager chip is dropped on the very next change while the stores it resolved
// stay. The value handed to the bar must come from the page's own state, whole.
const PAGES = execSync(
  "grep -rl '<StandardFilterBar' --include=*.tsx src | grep -v __tests__", { encoding: 'utf8' })
  .split('\n').filter(Boolean)
ok('K1 the sweep found the adopting pages', PAGES.length > 20)
const REBUILD = /const\s+[A-Za-z0-9_]+\s*:\s*StandardFilterValue\s*=\s*\{/
let rebuilt = [], literal = []
for (const f of PAGES) {
  const code = strip(readFileSync(f, 'utf8'))
  if (REBUILD.test(code)) rebuilt.push(f)
  for (const m of code.matchAll(/<StandardFilterBar\b[\s\S]{0,400}?value=\{([^\n]*)/g)) {
    if (m[1].trimStart().startsWith('{')) literal.push(f)
  }
}
ok(`K2 no adopting page rebuilds the filter value as a const${rebuilt.length ? ' — ' + rebuilt.join(', ') : ''}`,
  rebuilt.length === 0)
ok(`K3 no adopting page hands the bar an object literal${literal.length ? ' — ' + literal.join(', ') : ''}`,
  literal.length === 0)
// NEGATIVE CONTROLS for K2/K3 — proven against the shape this very page shipped with.
ok('K2b negative control — the sweep notices a rebuilt value',
  REBUILD.test('  const filt: StandardFilterValue = { ...emptyStandardFilter(), stores: selStores }'))
ok('K3b negative control — the sweep notices an inline literal',
  [...'<StandardFilterBar value={{ stores: a, markets: b }} onChange={f} />'
    .matchAll(/<StandardFilterBar\b[\s\S]{0,400}?value=\{([^\n]*)/g)][0][1].trimStart().startsWith('{'))

// K4 — AN OPTION SOURCE THAT DOES NOT CARRY MANAGERS HIDES THE CONTROL IN SILENCE. The bar fetches
// manager options itself only when no `optionsUrl` is given; an adopter that points `optionsUrl` at
// some other endpoint would get a bar with no manager picker and nothing would say so.
const OPTURL = [...execSync(
  "grep -rhn 'optionsUrl=' --include=*.tsx src/app src/components || true", { encoding: 'utf8' })
  .matchAll(/optionsUrl=\{?[`'"]([^`'"]+)/g)].map(m => m[1])
ok('K4 the sweep found the option-source adopters', OPTURL.length > 10)
const foreign = OPTURL.filter(u => !u.includes('core/filter-options'))
ok(`K5 every option source carries the managers${foreign.length ? ' — ' + foreign.join(', ') : ''}`,
  foreign.length === 0)
ok('K5b negative control — the sweep notices a foreign option source',
  ['/api/v1/commcalc/own-options'].filter(u => !u.includes('core/filter-options')).length === 1)
// K6 — the bar offers the control by DEFAULT, so a report gets it without being taught.
const BAR = strip(readFileSync('src/components/StandardFilterBar.tsx', 'utf8'))
ok('K6 the manager control is on by default', /managers:\s*true/.test(BAR))

// ─── §L THE PICK AND ITS RESOLUTION CANNOT COME APART (§CORE-87) ─────────────────────────────────
//
// `storeKeys` / `repKeys` carry the pick resolved into every spelling of the stores, and every
// identifier of the people, it names. They are only ever right while they are written TOGETHER with
// the pick they resolve: a `stores:` written without its `storeKeys:` leaves the previous
// resolution in place and the report keeps narrowing to a store the reader has stopped asking for.
const SF_SRC = strip(readFileSync('src/lib/standard-filters.ts', 'utf8'))
const MF_SRC = strip(readFileSync('src/lib/manager-filter.ts', 'utf8'))
ok('L1 the matcher reads the resolved store spellings', /sel\.storeKeys\s*\?/.test(SF_SRC))
ok('L2 the matcher reads the resolved people keys', /sel\.repKeys\s*\?/.test(SF_SRC))
// L3 — the store comparison must fold punctuation, or a code written `B - 2612` misses `B-2612`.
ok('L3 the resolved store keys are compared with the shared squash', /squashStore\(/.test(SF_SRC))
ok('L4 the squash is imported from the one home, not re-declared',
  /import\s*\{[^}]*squashStore[^}]*\}\s*from\s*'\.\/store-market'/.test(SF_SRC)
  && !/const\s+squashStore\s*=/.test(SF_SRC))
// L5/L6 — the manager pick writes BOTH resolutions explicitly, never through the spread.
ok('L5 a manager pick writes the resolved store spellings', /storeKeys:/.test(MF_SRC))
ok('L6 a manager pick writes the resolved people keys', /repKeys:/.test(MF_SRC))
// L7 — every page that writes a store pick writes its resolution in the same object.
const WRITERS = execSync(
  "grep -rln 'stores:' --include=*.tsx src/app | grep -v __tests__ || true", { encoding: 'utf8' })
  .split('\n').filter(Boolean)
// A NON-EMPTY store pick written into a spread of a filter value. Empty is exempt: the matcher's
// own guard is `sel.stores.length`, so a resolution left behind an emptied pick is inert.
const PICK_RE = /\{\s*\.\.\.[A-Za-z0-9_.]+\s*,[^{}]*\bstores:\s*\[[^\]{}]+\][^{}]*\}/g
const stale = []
for (const f of WRITERS) {
  const code = strip(readFileSync(f, 'utf8'))
  // A page writing a store pick INTO a filter value: `stores: [x]` beside a spread of the value.
  for (const m of code.matchAll(PICK_RE)) {
    if (!/storeKeys:/.test(m[0])) stale.push(`${f}: ${m[0].slice(0, 70)}`)
  }
}
ok(`L7 no page writes a store pick without its resolution${stale.length ? ' — ' + stale.join(' | ') : ''}`,
  stale.length === 0)
ok('L7b negative control — the sweep notices a pick written without its resolution',
  [...'{ ...f, stores: [st], markets: [] }'.matchAll(
    PICK_RE)]
    .filter(m => !/storeKeys:/.test(m[0])).length === 1)
ok('L7c negative control — and passes the shape that writes both',
  [...'{ ...f, stores: [st], storeKeys: [st] }'.matchAll(
    PICK_RE)]
    .filter(m => !/storeKeys:/.test(m[0])).length === 0)
// L8 — A PICKER BUILT FROM A MONTH'S DATA can only offer what that month happened to contain, and a
// store that earned nothing is exactly the store the reader went looking for (§58.10's class).
const OWN = execSync(
  "grep -rn 'options={data?\\.\\(store_options\\|stores\\|markets\\)' --include=*.tsx src/app || true",
  { encoding: 'utf8' }).split('\n').filter(Boolean)
ok(`L8 no page builds a store or market picker from its own report payload${OWN.length ? ' — ' + OWN.join(' | ') : ''}`,
  OWN.length === 0)
ok('L8b negative control — the sweep\'s own pattern matches that shape',
  /options=\{data\?\.(store_options|stores|markets)/
    .test("        <MultiSelect value={sel} options={data?.store_options || []} />"))

// L9 — the ids travel with the names, or the reports keyed on `employee_id` are filtered to nothing.
ok('L9 the reach carries the employee ids beside the names', /repIds/.test(MF_SRC))
ok('L10 the payload reader keeps them', /rep_ids/.test(MF_SRC))

console.log(`\n  manager-filter proof: ${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
