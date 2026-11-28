// Proof harness — BACK AND NEXT ON A WORKFLOW STEP (index §CORE-54).
//
// Owner 2026-11-28: "when you leave one step to go the next it does not let you go anywhere and yth
// euser has to search what next, the whole idea of the work flow is lost,, the system should give 2
// options either go back or go to teh next step … and this should be a part of all work flows".
//
// Like the other provers here, this does NOT re-implement anything: it transpiles the REAL pure
// module src/lib/workflow-step.ts with the project's own TypeScript compiler and executes it. A
// renamed or removed export fails loudly rather than silently proving nothing.
//
// WHAT IT PINS, and why each one is a defect if it breaks:
//   · a URL that names no step renders NO bar — a workflow aid on every page is noise
//   · half a pair (workflow without step, or step without workflow) is not a step — asking the
//     server about it is a read that can only answer null
//   · the LAST step says "Finish in …", never "Next step" — promising a step that does not exist is
//     the same dead end facing the other way
//   · the FIRST step's Back is the board, and every later step still offers the board separately,
//     so nobody three steps in needs the browser's history
//   · a located pair with a nonsense position renders nothing rather than "Step 0 of 0"
//   · the link for a step is LOOKED UP from the server's own list, never rebuilt here
//
// Run:  node frontend/prove_workflow_step.mjs      (no network, no DB, no browser, no React)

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
  const dir = mkdtempSync(join(tmpdir(), 'wfstepproof-'))
  const modPath = join(dir, 'm.mjs')
  writeFileSync(modPath, js, 'utf8')
  return import(pathToFileURL(modPath).href)
}

const m = await loadModule('src/lib/workflow-step.ts')
const { PARAM_WORKFLOW, PARAM_STEP, stepParams, claimsAStep, stepBar, backLabel, nextLabel,
        hrefForStep } = m
for (const [n, f] of Object.entries({ stepParams, claimsAStep, stepBar, backLabel, nextLabel, hrefForStep }))
  must(typeof f === 'function', `${n} did not export a function from workflow-step.ts`)
must(PARAM_WORKFLOW === 'wf' && PARAM_STEP === 'wfstep',
     'the parameter names must match workflow_index.PARAM_WORKFLOW / PARAM_STEP')

// A located middle step, exactly the shape GET /core/workflows returns under `located`.
const MIDDLE = {
  workflow: 'payroll_run', workflow_title: 'Running payroll', subject: "this store's pay period",
  step: 'exceptions', step_title: 'Fix the exceptions', why: 'Nobody is paid off a punch nobody checked.',
  position: 3, total: 7, href: '/storeops/payroll/clock-variances',
  board: '/storeops/payroll-workflow', board_title: 'Running payroll',
  back: { is_board: false, step: 'basis', title: 'What is paying them', href: '/storeops/payroll/clock-variances?wf=payroll_run&wfstep=basis', why: '' },
  next: { is_board: false, step: 'approval', title: 'Hours approved', href: '/storeops/payroll/approvals?wf=payroll_run&wfstep=approval', why: '' },
}
const FIRST = {
  ...MIDDLE, step: 'punches', step_title: 'The punches', position: 1,
  back: { is_board: true, step: null, title: 'Running payroll', href: '/storeops/payroll-workflow', why: '' },
  next: { is_board: false, step: 'basis', title: 'What is paying them', href: '/x?wf=payroll_run&wfstep=basis', why: '' },
}
const LAST = {
  ...MIDDLE, step: 'run', step_title: 'Run it, and the rest', position: 7,
  back: { is_board: false, step: 'preflight', title: 'The preflight gate', href: '/x?wf=payroll_run&wfstep=preflight', why: '' },
  next: { is_board: true, step: null, title: 'Running payroll', href: '/storeops/payroll-workflow', why: '' },
}

console.log('\nA. reading the two parameters out of a URL')
ck('a full search string names the workflow and the step',
   stepParams('?wf=schedule_week&wfstep=shifts').workflow === 'schedule_week'
   && stepParams('?wf=schedule_week&wfstep=shifts').step === 'shifts')
ck('the leading ? is optional', stepParams('wf=a&wfstep=b').step === 'b')
ck("a screen's own parameters do not get in the way",
   stepParams('week=2026-11-23&wf=schedule_week&wfstep=coverage').step === 'coverage')
ck('no parameters → empty, never a guess',
   stepParams('').workflow === '' && stepParams(null).step === '' && stepParams(undefined).step === '')

console.log('\nB. when there is nothing to say, nothing is said')
ck('an ordinary page claims no step', claimsAStep('week=2026-11-23') === false)
ck('a workflow with no step is NOT a step', claimsAStep('wf=payroll_run') === false)
ck('a step with no workflow is NOT a step', claimsAStep('wfstep=punches') === false)
ck('both together are a step', claimsAStep('wf=payroll_run&wfstep=punches') === true)
ck('an empty value is not a value', claimsAStep('wf=&wfstep=punches') === false)
ck('a null located pair paints nothing', stepBar(null) === null && stepBar(undefined) === null)
ck('a located pair with no position paints nothing rather than "Step 0 of 0"',
   stepBar({ ...MIDDLE, position: 0 }) === null && stepBar({ ...MIDDLE, total: 0 }) === null)
ck('a located pair missing its step paints nothing', stepBar({ ...MIDDLE, step: '' }) === null)

console.log('\nC. where you are')
ck('the line says the step, the count and the workflow',
   stepBar(MIDDLE).where === 'Step 3 of 7 · Running payroll')
ck("the step's own reason is carried through", stepBar(MIDDLE).why.startsWith('Nobody is paid'))
ck('the board is always offered, with its title', stepBar(MIDDLE).board.href === '/storeops/payroll-workflow'
   && stepBar(MIDDLE).board.title === 'Running payroll')

console.log('\nD. the words on the two controls — the whole of the owner\'s ask')
ck('a middle step offers the step before it by name', backLabel(stepBar(MIDDLE)) === '← What is paying them')
ck('a middle step offers the step after it by name', nextLabel(stepBar(MIDDLE)) === 'Next: Hours approved →')
ck('the FIRST step goes back to the workflow, not to a step that does not exist',
   stepBar(FIRST).atStart === true && backLabel(stepBar(FIRST)) === '← Back to Running payroll')
ck('the LAST step does not promise a next step',
   stepBar(LAST).atEnd === true && nextLabel(stepBar(LAST)) === 'Finish in Running payroll →')
ck('the last step still names the step before it', backLabel(stepBar(LAST)) === '← The preflight gate')
ck('no label is ever empty on a located step',
   [FIRST, MIDDLE, LAST].every(p => backLabel(stepBar(p)) && nextLabel(stepBar(p))))
ck('nothing located → no labels', backLabel(null) === '' && nextLabel(null) === '')

console.log('\nE. a step link is LOOKED UP, never rebuilt in the browser')
const SERVED = [
  { key: 'budget', title: 'Hours budget', screen: '/storeops/hours-budget', href: '/storeops/hours-budget?wf=schedule_week&wfstep=budget' },
  { key: 'shifts', title: 'Lay out the shifts', screen: '/storeops/schedule', href: '/storeops/schedule?wf=schedule_week&wfstep=shifts' },
]
ck("the server's own link for the step is used verbatim",
   hrefForStep(SERVED, 'shifts') === '/storeops/schedule?wf=schedule_week&wfstep=shifts')
ck('a step the list does not hold falls back to what the caller had',
   hrefForStep(SERVED, 'nope', '/storeops/schedule') === '/storeops/schedule')
ck('a server that has not been updated yet still links SOMEWHERE (degrade, never break)',
   hrefForStep([{ key: 'shifts', screen: '/storeops/schedule' }], 'shifts') === '/storeops/schedule')
ck('no list at all → the fallback', hrefForStep(null, 'shifts', '/x') === '/x' && hrefForStep(undefined, 'a') === '')
ck('the lookup is by KEY, so two steps sharing one screen keep their own links',
   hrefForStep([{ key: 'coverage', screen: '/storeops/schedule', href: '/storeops/schedule?wf=schedule_week&wfstep=coverage' },
                { key: 'shifts', screen: '/storeops/schedule', href: '/storeops/schedule?wf=schedule_week&wfstep=shifts' }],
               'coverage').endsWith('wfstep=coverage'))

console.log('\nF. negative controls — each planted defect must be CAUGHT by the rules above')
ck('a bar built from a pair the server could not locate is null (the stale-bookmark case)',
   stepBar(null) === null)
ck('"Next step" on the last step would be a promise of a step that does not exist',
   nextLabel(stepBar(LAST)) !== 'Next: Running payroll →')
ck('the first step must NOT claim a previous step', stepBar(FIRST).back.is_board === true)

console.log(`\n${fail === 0 ? 'PASS' : 'FAIL'} — ${pass} ok, ${fail} failed`)
process.exit(fail === 0 ? 0 : 1)
