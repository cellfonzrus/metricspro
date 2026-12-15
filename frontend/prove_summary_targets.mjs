// ── PROOF: the store / employee summary's box column and target columns (src/lib/summary-targets.ts)
//
// OWNER ASK 2026-12-15, verbatim: *"Need a summary report on the app which gives an overview of total
// boxes , sum of new activations , upgrades and accessories sold per store and a tab for employees
// filtered with standard filters and how many activations away from target accessories and
// activations , filters should have day range"*.
//
// The counts, the goals and the subtraction are all the SERVER's (index §COMMCALC-126 — proven in
// `backend/harness_store_employee_summary.py`). What only this half can prove is the DISPLAY
// contract, which is where the same class of defect reappears in a different costume: a cell that
// prints 0 for a figure nobody measured, or a row that picks up somebody else's goal.
//
//   A  a row finds its own goal by its own label, and the server's spelling bridges are honoured
//   B  the TOTAL row reads the company roll-up, never a sum taken here
//   C  the LABEL KEY picks the book, not the tab on screen — the export renders both sheets at once
//   D  absent is absent: no goal, no measurement, a failed read and a stale month are all null
//   E  nothing declared means no box count is stated — never 0
//   F  the page wiring: the columns exist on both tabs, read this module, and hold no arithmetic
//
// This drives the REAL shipped module (see ts_import.mjs for why there is no re-implementation).
// Run: node frontend/prove_summary_targets.mjs
import { execSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { importSrc } from './ts_import.mjs'

const S = await importSrc('@/lib/summary-targets')

let pass = 0, fail = 0
const ok = (what, cond) => { if (cond) pass++; else fail++; console.log(`  ${cond ? 'PASS' : 'FAIL'} ${what}`) }

const PERIOD = 'December 2026'
const cell = (goal, achieved, need) => ({ goal, achieved, need })
// The shape the endpoint serves. The store appears under BOTH the roster spelling and the feed
// spelling because the SERVER bound them (live, house org: "1 S 60th St, Philadelphia" on the
// roster, "1 S 60th street" in the sales rows), and a person under their declared aliases.
const ROSTER = '1 S 60TH ST, PHILADELPHIA', FEED = '1 S 60TH STREET'
const storeCell = { activations: cell(50, 3, 47), accessories: cell(5000, 50, 4950) }
const anaCell = { activations: cell(30, 12, 18), accessories: cell(3000, 900, 2100),
                  basis: 'measured', reason: null, stores: [ROSTER] }
const benCell = { activations: cell(null, 4, null), basis: 'not_measured_no_person_hours',
                  reason: 'no published shifts', stores: [ROSTER] }
const TGT = {
  period: PERIOD,
  by_store: { [ROSTER]: storeCell, [FEED]: storeCell },
  by_employee: { 'ANA MARTINEZ': anaCell, ANA: anaCell, BEN: benCell },
  totals: { activations: cell(50, 3, 47), accessories: cell(5000, 50, 4950) },
  degraded: false, degraded_reason: null,
}

console.log('\nA · a row finds its own goal by its own label')
ok('A1 the store\'s goal and what is left of it',
  S.targetCell(TGT, 'store', ROSTER, 'activations', PERIOD)?.need === 47)
ok('A2 the FEED spelling of that store reaches the same cell (the server bound it)',
  S.targetCell(TGT, 'store', FEED, 'activations', PERIOD)?.need === 47)
ok('A3 case and surrounding whitespace do not decide whether a row has a goal',
  S.targetCell(TGT, 'store', `  ${FEED.toLowerCase()} `, 'activations', PERIOD)?.need === 47)
ok('A4 a person\'s own apportioned goal, not their store\'s',
  S.targetCell(TGT, 'employee', 'Ana Martinez', 'activations', PERIOD)?.goal === 30)
ok('A5 a declared alias of that person reaches the same goal',
  S.targetCell(TGT, 'employee', 'ana', 'activations', PERIOD)?.goal === 30)
ok('A6 a store nobody measured invents nothing',
  S.targetCell(TGT, 'store', 'A STORE WITH NO GOAL', 'activations', PERIOD) === null)

console.log('\nB · the TOTAL row reads the roll-up the targets report publishes')
ok('B1 the pinned total carries the company goal', S.targetCell(TGT, 'store', 'TOTAL', 'activations', PERIOD)?.goal === 50)
ok('B2 …on the employee tab too — one roll-up, not one per grain',
  S.targetCell(TGT, 'employee', 'TOTAL', 'activations', PERIOD)?.goal === 50)
ok('B3 a total for a category the roll-up does not carry states nothing',
  S.targetCell(TGT, 'store', 'TOTAL', 'tablets', PERIOD) === null)

console.log('\nC · the LABEL KEY picks the book, never the tab on screen')
ok('C1 the employee book is not reachable through the store key',
  S.targetCell(TGT, 'store', 'ANA MARTINEZ', 'activations', PERIOD) === null)
ok('C2 …and the store book is not reachable through the employee key',
  S.targetCell(TGT, 'employee', ROSTER, 'activations', PERIOD) === null)

console.log('\nD · absent is absent — never a gap of zero')
ok('D1 a person the schedule could not measure has no goal',
  S.targetCell(TGT, 'employee', 'Ben', 'activations', PERIOD)?.goal === null)
ok('D2 …and no "to go" figure, which is not the same as 0 to go',
  S.targetCell(TGT, 'employee', 'Ben', 'activations', PERIOD)?.need === null)
ok('D3 a failed targets read states nothing at all', S.targetCell(null, 'store', ROSTER, 'activations', PERIOD) === null)
ok('D4 a payload for a month the reader has already left is ignored',
  S.targetCell(TGT, 'store', ROSTER, 'activations', 'November 2026') === null)
ok('D5 …and is NOT ignored for the month it is actually about',
  S.targetCell(TGT, 'store', ROSTER, 'activations', PERIOD) !== null)
ok('D6 a blank label reads nothing', S.targetCell(TGT, 'store', '', 'activations', PERIOD) === null)
ok('D7 a person\'s own `reason` is never mistaken for a category cell',
  S.targetCell(TGT, 'employee', 'Ben', 'reason', PERIOD) === null)

console.log('\nE · nothing declared means no box count is stated')
ok('E1 a company that declared a box vocabulary states its count',
  S.boxValue({ basis: 'declared', field: 'department' }, 7) === 7)
ok('E2 a company that declared none states NOTHING — not 0',
  S.boxValue({ basis: 'not_declared', field: 'department' }, 0) === null)
ok('E3 …even if the count arrived non-zero, because the gate could not have identified it',
  S.boxValue({ basis: 'not_declared' }, 4) === null)
ok('E4 a MEASURED zero is still a zero for a company that did declare',
  S.boxValue({ basis: 'declared' }, 0) === 0)
ok('E5 an older server that reports no declaration at all behaves as before',
  S.boxValue(null, 3) === 3 && S.boxesAreDeclared(null) === true)
ok('E6 negative control — the banner predicate can go false', S.boxesAreDeclared({ basis: 'not_declared' }) === false)

console.log('\nE2 · a declaration that exists but fits nothing is the defect presence hides')
ok('E7 declared, sales in the month, and not one box identified → say so',
  S.boxDeclarationFitsNothing({ basis: 'declared' }, 0, 57153) === true)
ok('E8 …but a month with no sales at all is not a mapping problem',
  S.boxDeclarationFitsNothing({ basis: 'declared' }, 0, 0) === false)
ok('E9 …and a declaration that identified something is working',
  S.boxDeclarationFitsNothing({ basis: 'declared' }, 4246, 57153) === false)
ok('E10 a company that declared nothing gets its own, louder message instead',
  S.boxDeclarationFitsNothing({ basis: 'not_declared' }, 0, 57153) === false)

console.log('\nF · the page wiring')
const PAGE = readFileSync('src/app/(platform)/commcalc/exec/mtd/page.tsx', 'utf8')
ok('F1 the page asks this module for the box cell', /boxValue\(boxVocab, r\.boxes\)/.test(PAGE))
ok('F2 the page asks this module for every target cell',
  (PAGE.match(/tgtCell\(lk, r\[lk\]/g) || []).length === 4)
ok('F3 the target cells pass the LABEL KEY, so the export\'s two sheets cannot swap books',
  !/tgtCell\((tab|'location')/.test(PAGE))
ok('F4 the four target columns are declared once, so both tabs and both export sheets carry them',
  ['target_activations', 'to_go_activations', 'target_accessories', 'to_go_accessories']
    .every(f => (PAGE.match(new RegExp(`field: '${f}'`, 'g')) || []).length === 1))
ok('F5 the box column is declared once and carried by both tabs',
  (PAGE.match(/field: 'boxes'/g) || []).length === 1)
ok('F6 every new column carries a header tip saying what it rests on',
  ['boxes', 'target_activations', 'to_go_activations', 'target_accessories', 'to_go_accessories']
    .every(f => new RegExp(`\\n\\s+${f}:`).test(PAGE)))
ok('F7 the page performs NO subtraction of its own for these columns',
  !/goal\s*-\s*achieved/.test(PAGE) && !/\.goal\s*-\s*\w+\.achieved/.test(PAGE))
ok('F8 a company with no declaration is told where the declaration is made (§COMMCALC-99)',
  /boxesAreDeclared\(boxVocab\)/.test(PAGE) && /ScreenLink to="sales_report_settings"/.test(PAGE))
ok('F9 a failed targets read is stated on the page, not left as empty cells',
  /tgt\?\.degraded/.test(PAGE))
ok('F9b a declaration that fits nothing is surfaced on the page, not shown as a zero',
  /boxDeclarationFitsNothing\(/.test(PAGE))
// The module may hold no company's vocabulary: the categories are the company's own declared axis,
// which travels from the server. RULE TWO.
const LIB = readFileSync('src/lib/summary-targets.ts', 'utf8')
const BODY = LIB.replace(/\/\/[^\n]*/g, '').replace(/\/\*[\s\S]*?\*\//g, '')
ok('F10 the module names no company\'s category vocabulary',
  !/'activations'|"activations"|'accessories'|"accessories"/.test(BODY))
ok('F10b negative control — that sweep can see such a literal',
  /'activations'/.test("const x = 'activations'"))
// Nobody else may grow a second copy of these two rules.
// Scoped to the BOX question: a `basis === 'declared'` elsewhere is a different declaration (the
// closing pages ask it of a cash figure), and a lock that reddens on an unrelated fact gets relaxed.
const COPIES = execSync(
  "grep -rlnE 'box_vocabulary\\b' --include=*.tsx --include=*.ts src || true",
  { encoding: 'utf8' }).split('\n').filter(Boolean)
    .filter(f => !f.endsWith('lib/summary-targets.ts')
      && !f.endsWith('commcalc/exec/mtd/page.tsx'))
ok(`F11 no page reads the box declaration for itself instead of asking this module${COPIES.length ? ' — ' + COPIES.join(' | ') : ''}`,
  COPIES.length === 0)
ok('F11b negative control — the sweep does find the two files that may read it',
  execSync("grep -rlnE 'box_vocabulary\\b' --include=*.tsx --include=*.ts src || true",
    { encoding: 'utf8' }).split('\n').filter(Boolean).length >= 1)

console.log(`\n  summary-targets proof: ${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
