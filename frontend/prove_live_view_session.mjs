// Proof + LOCK — §COMMCALC-106: a live view that has lost its session SAYS SO, and a refused input is
// reported. Owner, 2026-12-07: "when i click on sign in i have search for the right spot to hit the
// mouse for oth signin and also the captcah". Measured in core.access_log: 132 of 134
// POST .../live-login/input answered 400 ("No live session running"), every one before the
// live-login/start that followed. His aim was never the problem; the screen said nothing.
//
// This imports the REAL src/lib/live-view.ts as it ships (ts_import.mjs, Node 22 type stripping) —
// no second copy of the logic — and then reads both callers' source to prove they dereference it.
//
// Run:  node frontend/prove_live_view_session.mjs      (no network, no DB, no browser, no React)
import './ts_import.mjs'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
let pass = 0, fail = 0
const ck = (label, cond) => { if (cond) { pass++; console.log(`  ok  ${label}`) } else { fail++; console.error(`  XX  ${label}`) } }
const read = (rel) => readFileSync(join(HERE, rel), 'utf8')

const { liveViewVerdict, inputRefusalNotice, LIVE_ENDED_NOTICE } =
  await import('./src/lib/live-view.ts')

console.log('\nA. the two readings of one answer — THE defect, replayed')
const idle = { phase: 'idle', shot: null, seq: 0 }
ck('a view that has NEVER shown a frame reads "no session" as STARTING — unchanged, so a session ' +
   'being spawned does not flash an error',
   liveViewVerdict(idle, false).state === 'starting')
ck('…and keeps polling for it', liveViewVerdict(idle, false).keepPolling === true)
ck('…and says nothing, because there is nothing to say yet',
   liveViewVerdict(idle, false).notice === null)
ck('a view that HAS shown a frame reads the SAME answer as ENDED — the session died',
   liveViewVerdict(idle, true).state === 'ended')
ck('…so the page stops pretending it can be driven', liveViewVerdict(idle, true).drivable === false)
ck('…stops asking for frames of a session that is gone',
   liveViewVerdict(idle, true).keepPolling === false)
ck('…and SAYS so, which is the whole fix', liveViewVerdict(idle, true).notice === LIVE_ENDED_NOTICE)
ck('the notice tells the operator the screen is stale AND that clicks do not reach the portal',
   /last picture/.test(LIVE_ENDED_NOTICE) && /no longer/.test(LIVE_ENDED_NOTICE))
ck('…and names no button that exists on only one of the two surfaces',
   !/Live login/.test(LIVE_ENDED_NOTICE))

console.log('\nB. a live session is live, whatever has been seen before')
for (const seen of [false, true]) {
  const live = { phase: 'human_action', shot: 'data:image/jpeg;base64,AA', seq: 7, changed: true }
  const v = liveViewVerdict(live, seen)
  ck(`an answering session is live and drivable (seenFrame=${seen})`,
     v.state === 'live' && v.drivable && v.keepPolling && v.notice === null)
}
ck('a session with a phase but no new frame is still LIVE — an unchanged payload is not an absence',
   liveViewVerdict({ phase: 'human_action', shot: null, changed: false }, true).state === 'live')
ck('a null answer (a dropped poll) on a view that saw a frame reads as ENDED, not as live',
   liveViewVerdict(null, true).state === 'ended')
ck('…and on a view that never saw one, as still starting',
   liveViewVerdict(undefined, false).state === 'starting')

console.log('\nC. a refused input ALWAYS answers something')
ck("the backend's own sentence is passed through, not replaced by one of ours",
   inputRefusalNotice({ message: 'No live session running — click 🔴 Live login to start one.' })
     === 'No live session running — click 🔴 Live login to start one.')
ck('a `detail` body (what FastAPI actually returns) is read too',
   inputRefusalNotice({ detail: 'click needs numeric x,y in 0..1' })
     === 'click needs numeric x,y in 0..1')
ck('only the first line — a stack or a transcript buries the answer',
   inputRefusalNotice({ message: 'No live session running\n  at foo\n  at bar' })
     === 'No live session running')
ck('an error with nothing to say STILL answers — silence is the defect',
   inputRefusalNotice(new Error('')).length > 0)
ck('…and so does a null', inputRefusalNotice(null).length > 0)
ck('a bounded sentence — this is read by a human, not a log',
   inputRefusalNotice({ message: 'x'.repeat(900) }).length <= 200)

console.log('\nD. BOTH callers dereference the one home — no second copy of either fact')
const callers = [
  ['src/app/(platform)/commcalc/email-imports/page.tsx', 'the commcalc live login'],
  ['src/components/supply/LiveVendorWindow.tsx', 'the supply live vendor window'],
]
for (const [rel, what] of callers) {
  const src = read(rel)
  ck(`${what} imports the one home`, /from '@\/lib\/live-view'/.test(src))
  ck(`${what} asks liveViewVerdict what the frame answer means`, /liveViewVerdict\(/.test(src))
  ck(`${what} reports a refused input through inputRefusalNotice`, /inputRefusalNotice\(/.test(src))
  // THE RATCHET: the private reading of `{phase:'idle', shot:null}` may not come back.
  ck(`${what} no longer reads "no session" itself — that private test IS the defect`,
     !/phase === 'idle'/.test(src))
  ck(`${what} no longer promises that "the frame poll shows it" over a swallowed input`,
     !/frame poll shows it/.test(src))
}

console.log('\nE. negative controls — the pre-change shapes must read as broken')
const preChange = (r) => (!r || (r.phase === 'idle' && !r.shot)) ? 'starting' : 'live'
ck('control: the pre-§106 reading answered STARTING for a session that had ended',
   preChange(idle) === 'starting' && liveViewVerdict(idle, true).state === 'ended')
const preSwallow = () => undefined
ck('control: the pre-§106 input catch answered nothing at all',
   preSwallow() === undefined && inputRefusalNotice(new Error('x')) !== undefined)
ck('control: a verdict that ignored seenFrame would pass every §B check and fail §A — which is why ' +
   '§A asserts the SAME answer read two ways',
   liveViewVerdict(idle, false).state !== liveViewVerdict(idle, true).state)

const home = read('src/lib/live-view.ts')
ck('the one home is PURE — no React, no api(), no fetch',
   !/from 'react'/.test(home) && !/@\/lib\/client/.test(home) && !/fetch\(/.test(home))
for (const w of ['theupsstore', 'upsstore', 'frs.']) {
  ck(`no portal, vendor or tenant is named in the one home: ${w}`,
     !new RegExp(w, 'i').test(home))
}

console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
