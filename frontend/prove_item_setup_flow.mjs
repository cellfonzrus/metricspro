// Proof harness — THE FLOW CHART FOR A THING YOU JUST ADDED (index §CORE-100).
//
// Owner 2026-12-17: "where ever we have any new item to be introduced the next logical step should be
// wired into it and a flow chart shown to tell the user what steps are required to complete the set
// up of that feature or kpi or import or employee or store etc".
//
// Like the other provers here, this does NOT re-implement anything: it transpiles the REAL pure
// module src/lib/item-setup-flow.ts with the project's own TypeScript compiler and executes it. A
// renamed or removed export fails loudly rather than silently proving nothing.
//
// WHAT IT PINS, and why each one is a defect if it breaks:
//   · a plan with no steps paints NOTHING — an empty chart reads as "fully set up", which is the
//     plausible-looking answer this whole package exists to abolish
//   · the chain WRAPS, and a wrapped arrow is drawn as a visible hook — a chart whose chain appears
//     to stop is a chart that stops being read
//   · every step that is drawn is also ANNOUNCED, so the drawing is not the only way to read it
//   · `skipped` is settled and is NOT done — a tenant that runs no time clock must not read as a
//     tenant whose time clock is set up
//   · the summary never congratulates work it cannot see, and names the next step when there is one
//   · the board link is LOOKED UP from the server's answer, never rebuilt here
//
// Run:  node frontend/prove_item_setup_flow.mjs      (no network, no DB, no browser, no React)

import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { dirname, join } from 'node:path'
import { createRequire } from 'node:module'

const HERE = dirname(fileURLToPath(import.meta.url))
const require_ = createRequire(import.meta.url)
const ts = require_('typescript')

let pass = 0, fail = 0
const ck = (label, cond) => { if (cond) { pass++; console.log(`  ok  ${label}`) } else { fail++; console.error(`  XX  ${label}`) } }
const must = (cond, msg) => { if (!cond) { console.error(`FATAL: ${msg}`); process.exit(2) } }

async function loadModule(relPath) {
  const src = readFileSync(join(HERE, relPath), 'utf8')
  const js = ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.ESNext } }).outputText
  const dir = mkdtempSync(join(tmpdir(), 'isf-'))
  const out = join(dir, 'm.mjs')
  writeFileSync(out, js)
  return import(pathToFileURL(out).href)
}

const M = await loadModule('src/lib/item-setup-flow.ts')
for (const fn of ['chart', 'chartLabel', 'summary', 'tone', 'isSettled', 'worthShowing', 'boardHref']) {
  must(typeof M[fn] === 'function', `src/lib/item-setup-flow.ts no longer exports ${fn}`)
}

const step = (key, status, extra = {}) => ({
  key, title: `Step ${key}`, why: 'because', required: true, screen: `/x/${key}`,
  status, label: status, needs_input: status === 'done' ? [] : ['something is missing'],
  blocked_by: [], ...extra,
})

const plan = (steps, extra = {}) => ({
  kind: 'store', title: 'Store', subject: 'this store', item_id: 'S1', item_label: 'S1',
  workflow: '', board: '', steps, total: steps.length,
  done: steps.filter(s => s.status === 'done' || s.status === 'skipped').length,
  required_total: steps.filter(s => s.required).length,
  required_done: steps.filter(s => s.required && (s.status === 'done' || s.status === 'skipped')).length,
  complete: steps.filter(s => s.required).every(s => s.status === 'done' || s.status === 'skipped'),
  resume: steps.find(s => s.status !== 'done' && s.status !== 'skipped')?.key ?? null, ...extra,
})

// ── nothing to show is nothing drawn ─────────────────────────────────────────────────────────────
console.log('\n§A AN EMPTY ANSWER PAINTS NOTHING')
ck('no plan at all shows nothing', M.worthShowing(null) === false && M.worthShowing(undefined) === false)
ck('a plan with no steps shows nothing — an empty chart reads as "fully set up"',
  M.worthShowing(plan([])) === false)
ck('a plan with steps shows', M.worthShowing(plan([step('a', 'needs_input')])) === true)
const empty = M.chart([])
ck('an empty chart has no size and no arrows', empty.width === 0 && empty.height === 0 && empty.arrows.length === 0)
ck('a step with no key is not drawn', M.chart([{ key: '', title: 'x' }]).nodes.length === 0)

// ── the chain ────────────────────────────────────────────────────────────────────────────────────
console.log('\n§B THE CHAIN IS A CHAIN, AND IT WRAPS')
const four = M.chart([step('a', 'done'), step('b', 'done'), step('c', 'needs_input'), step('d', 'not_started')], { perRow: 4 })
ck('four steps in one row', four.nodes.every(n => n.row === 0))
ck('three arrows join four boxes', four.arrows.length === 3)
ck('no arrow in one row is a wrap', four.arrows.every(a => !a.wrapped))
const seven = M.chart(['a', 'b', 'c', 'd', 'e', 'f', 'g'].map(k => step(k, 'not_started')), { perRow: 4 })
ck('seven steps wrap onto two rows', Math.max(...seven.nodes.map(n => n.row)) === 1)
ck('the wrap is drawn as a hook, not a jump', seven.arrows.filter(a => a.wrapped).length === 1)
ck('every consecutive pair is joined', seven.arrows.length === 6)
ck('the hook has more than two points so it is visibly a route',
  (seven.arrows.find(a => a.wrapped).d.match(/L /g) || []).length >= 4)
ck('the chart is as tall as its rows', seven.height > four.height)
ck('no box overlaps the one before it on the same row',
  seven.nodes.filter(n => n.row === 0).every((n, i, all) => i === 0 || n.x >= all[i - 1].x + all[i - 1].w))

// ── every drawn step is announced ────────────────────────────────────────────────────────────────
console.log('\n§C THE DRAWING IS NOT THE ONLY WAY TO READ IT')
const p3 = plan([step('a', 'done'), step('b', 'needs_input'), step('c', 'not_started')])
const c3 = M.chart(p3.steps)
const label = M.chartLabel(p3, c3)
ck('every drawn box appears in the spoken label', c3.nodes.every(n => label.includes(n.title)))
ck('the label names the item', label.includes('S1'))
ck('no steps, no label', M.chartLabel(p3, M.chart([])) === '')

// ── settled is not done ──────────────────────────────────────────────────────────────────────────
console.log('\n§D SKIPPED IS SETTLED AND IS NOT DONE')
ck('done is settled', M.isSettled('done') === true)
ck('skipped is settled', M.isSettled('skipped') === true)
ck('needs_input is not', M.isSettled('needs_input') === false)
ck('not_started is not', M.isSettled('not_started') === false)
ck('in_progress is not', M.isSettled('in_progress') === false)
ck('a skipped step is toned differently from a done one', M.tone('skipped') !== M.tone('done'))
ck('every status has a theme token and no colour literal',
  ['done', 'skipped', 'needs_input', 'in_progress', 'not_started'].every(s => M.tone(s).startsWith('var(--')))

// ── the sentence ─────────────────────────────────────────────────────────────────────────────────
console.log('\n§E THE SUMMARY SAYS WHAT IS LEFT AND NEVER CONGRATULATES WHAT IT CANNOT SEE')
const half = plan([step('a', 'done'), step('b', 'needs_input'), step('c', 'not_started')])
const s1 = M.summary(half)
ck('it counts what is required and still open', s1.includes('2 of 3'))
ck('it names the next step', s1.includes('Step b'))
ck('it says what the steps are about', s1.includes('this store'))
const finished = plan([step('a', 'done'), step('b', 'done')])
ck('all required done says exactly that, in those words', M.summary(finished).includes('required'))
ck('no plan, no sentence', M.summary(null) === '')
const oneLeft = plan([step('a', 'done'), step('b', 'needs_input')])
// "1 of 2 required steps" — the plural follows the TOTAL, which is the English, not the remainder.
ck('the plural follows the total, not the remainder', M.summary(oneLeft).includes('1 of 2 required steps'))
ck('a single required step reads in the singular',
  M.summary(plan([step('a', 'needs_input')])).includes('1 of 1 required step '))

// ── the board ────────────────────────────────────────────────────────────────────────────────────
console.log('\n§F THE GUIDED FLOW LINK IS THE SERVER\'S OWN')
ck('no board, no link', M.boardHref(plan([step('a', 'done')])) === '')
ck('a board is passed through unchanged',
  M.boardHref(plan([step('a', 'done')], { board: '/storeops/setup/employee-workflow?subject=E1' }))
  === '/storeops/setup/employee-workflow?subject=E1')
ck('nothing at all is empty, never "undefined"', M.boardHref(null) === '' && M.boardHref(undefined) === '')

console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
