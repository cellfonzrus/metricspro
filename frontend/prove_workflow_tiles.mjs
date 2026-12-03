// Proof harness — A GUIDED WORKFLOW IS ITS OWN TILE, IN THE GROUP ITS ROW DECLARES
// (owner Sanjot 2026-11-30: *"make schduling and payroll workflos as a separate tiles under
// schdueling and payroll & hr respectively"*, index §CORE-58).
//
// THE DEFECT. The payroll-run workflow — seven checks before a pay period can be run — was a card
// stacked INSIDE the Workforce hub's 'Schedule' master tile, and its menu row sat in the Workforce
// group. Payroll is its own group with its own hub, so the one guided flow somebody opens to run a
// pay period was two clicks deep in a tile about building next week's shifts.
//
// THE CLASS. "Which group does a workflow belong to" was answered TWICE — once by the row's position
// in `rbac.NAV` and once by which hub page's `GROUPS` literal happened to list it — and the two
// could disagree without anything failing. The fix: the NAV ROW is the one home (it already carries
// the board, the label, the icon, the module and the scopes; it now also carries `workflow`, the
// index key, `tile`, the master tile it IS, and `blurb`, the line that tile shows), and both hub
// pages DEREFERENCE it through `tile-hubs.workflowTileGroups(hub)`.
//
//   A. the declaration — every workflow row carries the whole fact, exactly once
//   B. the placement — which group each workflow's row sits in (the owner's ask, asserted by EQUALITY)
//   C. the tiles a hub renders are derived from those rows, and each is its OWN tile
//   D. the reported defect cannot come back: no payroll board among the Workforce hub's tiles
//   E. controls — the derivation reads the row, not a list beside it
//
// Run:  node frontend/prove_workflow_tiles.mjs      (no network, no DB, no React, no npm install)
import { importSrc } from './ts_import.mjs'

let pass = 0, fail = 0
const ck = (label, cond, extra) => {
  if (cond) { pass++; console.log(`  ok  ${label}`) }
  else { fail++; console.error(`  XX  ${label}${extra === undefined ? '' : '  ' + JSON.stringify(extra)}`) }
}
const section = t => console.log(`\n${t}`)
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b)

const R = await importSrc('@/lib/rbac')
const T = await importSrc('@/lib/tile-hubs')

// THE EXPECTED SETS, DECLARED AT MODULE LEVEL AND ASSERTED BY EQUALITY (harness_subject_set_lock §B1:
// a lock that bounds a size instead of naming its members is a lock that passes over a missing member).
// ONE DECLARATION PER WORKFLOW, carrying every fact this file asserts about it, so a fourth flow
// cannot be half declared — which is how a lock comes to check three of a row's five facts.
//
// `hub` is the HAND-WOVEN hub page that renders the workflow's tile, or null when its group's tiles
// come from the generic `/hub/<slug>` door instead (`subsFromItemTiles`, which reads the same `tile`
// field). "this group has no hub" and "this group's hub is the generic one" are different facts and
// only the first is a defect, so the difference is declared rather than left implicit.
//
// `module` and `scopes` are the row's EXISTING permission surface, asserted by equality so a tile
// placement cannot re-seed a role. They differ per group on purpose: a workflow row inherits the
// module and scope tier of the group it sits in, and one literal across all of them would force a
// flow to claim a module it has nothing to do with.
const WORKFLOW = {
  employee_setup: { group: 'Workforce', hub: '/storeops',
                    board: '/storeops/setup/employee-workflow', tile: 'Employee Setup Workflow',
                    module: 'storeops', scopes: ['all', 'market'] },
  schedule_week: { group: 'Workforce', hub: '/storeops',
                   board: '/storeops/schedule-workflow', tile: 'Scheduling Workflow',
                   module: 'storeops', scopes: ['all', 'market'] },
  payroll_run: { group: 'Payroll & HR', hub: '/payroll',
                 board: '/storeops/payroll-workflow', tile: 'Payroll Run Workflow',
                 module: 'storeops', scopes: ['all', 'market'] },
  // §COMMCALC-07.8, 2026-12-03 — getting a report emailed in and measured. Integrations & Imports
  // has no hand-woven hub page; its tiles come from the generic door.
  email_feed_setup: { group: 'Integrations & Imports', hub: null,
                      board: '/commcalc/email-feed-workflow', tile: 'Emailed Report Workflow',
                      module: 'commissions', scopes: ['all'] },
}
const KEYS = Object.keys(WORKFLOW)
const HAND = KEYS.filter(k => WORKFLOW[k].hub)              // rendered by a hand-woven hub page
const GENERIC = KEYS.filter(k => !WORKFLOW[k].hub)          // rendered by the generic /hub/ door
const WORKFLOW_GROUP = Object.fromEntries(KEYS.map(k => [k, WORKFLOW[k].group]))
const WORKFLOW_HUB = Object.fromEntries(HAND.map(k => [k, WORKFLOW[k].hub]))
const WORKFLOW_BOARD = Object.fromEntries(KEYS.map(k => [k, WORKFLOW[k].board]))
const WORKFLOW_TILE = Object.fromEntries(KEYS.map(k => [k, WORKFLOW[k].tile]))

// Every NAV row that declares itself a guided workflow, with the group it sits in.
const rows = []
for (const g of R.NAV) for (const it of g.items) if ((it.workflow || '').trim()) rows.push({ group: g.group, ...it })

section('A. the declaration — one row per workflow, carrying the whole fact')
ck('A1  the workflow keys NAV declares are exactly the indexed flows',
   eq([...new Set(rows.map(r => r.workflow))].sort(), Object.keys(WORKFLOW_GROUP).sort()),
   rows.map(r => r.workflow))
ck('A2  no workflow is declared twice (a second row is the copy this file exists to stop)',
   rows.length === Object.keys(WORKFLOW_GROUP).length, rows.length)
ck('A3  every row names the board it opens', rows.every(r => r.href === WORKFLOW_BOARD[r.workflow]),
   rows.map(r => [r.workflow, r.href]))
ck('A4  every row names the master tile it IS', rows.every(r => (r.tile || '') === WORKFLOW_TILE[r.workflow]),
   rows.map(r => [r.workflow, r.tile]))
ck('A5  every row carries the line its tile shows (a tile with no words is a dead card)',
   rows.every(r => typeof r.blurb === 'string' && r.blurb.trim().length > 40),
   rows.map(r => [r.workflow, (r.blurb || '').length]))
ck('A6  every row is tileOnly — the sidebar is cleaned up only BECAUSE the hub tile covers it',
   rows.every(r => r.tileOnly === true))
ck('A7  every row keeps its module and scopes, so no permission surface moved with the tile',
   rows.every(r => r.module === WORKFLOW[r.workflow].module
                && eq(r.scopes, WORKFLOW[r.workflow].scopes)),
   rows.map(r => [r.workflow, r.module, r.scopes]))

section('B. the placement — the owner\'s ask, asserted by equality')
ck('B1  each workflow\'s row sits in the group its placement declares',
   eq(Object.fromEntries(rows.map(r => [r.workflow, r.group])), WORKFLOW_GROUP),
   Object.fromEntries(rows.map(r => [r.workflow, r.group])))
ck('B2  the payroll run is NOT in the Workforce group any more (the reported defect)',
   (rows.find(r => r.workflow === 'payroll_run') || {}).group === 'Payroll & HR')
ck('B3  every declared group is a real NAV group', [...new Set(Object.values(WORKFLOW_GROUP))]
   .every(g => R.NAV.some(x => x.group === g)))

section('C. the tiles a hub renders are DERIVED from those rows')
const byHub = Object.fromEntries([...new Set(Object.values(WORKFLOW_HUB))]
  .map(h => [h, T.workflowTileGroups(h)]))
ck('C1  each hand-woven hub renders exactly the workflows its own group declares',
   Object.entries(byHub).every(([hub, tiles]) => eq(tiles.map(t => t.title).sort(),
     Object.keys(WORKFLOW_HUB).filter(k => WORKFLOW_HUB[k] === hub).map(k => WORKFLOW_TILE[k]).sort())),
   Object.fromEntries(Object.entries(byHub).map(([h, t]) => [h, t.map(x => x.title)])))
ck('C2  every tile is its OWN tile — exactly one item, which is how HubTiles navigates directly',
   Object.values(byHub).flat().every(t => t.items.length === 1),
   Object.values(byHub).flat().map(t => [t.title, t.items.length]))
ck('C3  the tile\'s single item opens the board',
   Object.values(byHub).flat().every(t => Object.values(WORKFLOW_BOARD).includes(t.items[0].href)),
   Object.values(byHub).flat().map(t => t.items[0].href))
ck('C4  the tile carries the row\'s own icon and words — nothing is invented',
   Object.values(byHub).flat().every(t => t.icon && t.desc && t.desc === t.items[0].desc
     && rows.some(r => r.tile === t.title && r.icon === t.icon && r.blurb === t.desc)))
ck('C5  a hub no NAV group declares renders nothing, rather than guessing',
   eq(T.workflowTileGroups('/nope/not-a-hub'), []) && eq(T.workflowTileGroups(''), []))
ck('C6  the hub is matched on its PATH, so a query string still resolves it',
   eq(T.workflowTileGroups('/payroll?tab=x').map(t => t.title), byHub['/payroll'].map(t => t.title)))

section('D. the reported defect cannot come back')
ck('D1  the payroll board is not offered by the Workforce hub',
   !byHub['/storeops'].some(t => t.items[0].href === WORKFLOW_BOARD.payroll_run),
   byHub['/storeops'].map(t => t.items[0].href))
ck('D2  the payroll hub offers it, as one tile of its own',
   byHub['/payroll'].length === 1 && byHub['/payroll'][0].items[0].href === WORKFLOW_BOARD.payroll_run
   && byHub['/payroll'][0].title === WORKFLOW_TILE.payroll_run)
ck('D3  no two workflows share a tile title — a shared title would stack them again',
   new Set(Object.values(WORKFLOW_TILE)).size === Object.keys(WORKFLOW_TILE).length)

section('E. controls — the derivation reads the ROW')
const nonWorkflow = R.NAV.flatMap(g => g.items).filter(it => !(it.workflow || '').trim() && (it.tile || '').trim())
ck('E1  an ordinary row that declares a `tile` is NOT turned into a workflow tile',
   nonWorkflow.length > 0 && !Object.values(byHub).flat()
     .some(t => nonWorkflow.some(it => it.href === t.items[0].href)), nonWorkflow.length)
ck('E2  every emitted tile is traceable to a row that declares a workflow',
   Object.values(byHub).flat().length === HAND.length,
   [Object.values(byHub).flat().length, HAND.length])
ck('E3  the hand-woven hubs partition THEIR workflows — none in both, none in neither',
   eq(Object.values(byHub).flat().map(t => t.items[0].href).sort(),
      HAND.map(k => WORKFLOW_BOARD[k]).sort()))
// A GENERIC-HUB WORKFLOW MUST NOT BE ADOPTED BY A HAND-WOVEN HUB, and must still reach a tile.
// Without the second half, declaring `hub: null` would be a way to excuse a workflow from having a
// tile at all — which is the dead card this whole file exists to stop.
ck('E4  a workflow whose group has no hand-woven hub is not rendered by one either',
   !Object.values(byHub).flat().some(t => GENERIC.some(k => t.items[0].href === WORKFLOW_BOARD[k])),
   Object.values(byHub).flat().map(t => t.items[0].href))
for (const k of GENERIC) {
  const group = R.NAV.find(g => g.group === WORKFLOW[k].group)
  const subs = group ? T.subsFromItemTiles(group.items) : []
  const mine = subs.find(sub => sub.name === WORKFLOW[k].tile)
  ck(`E5.${k}  the generic hub door still gives it a tile of its own, holding only its board`,
     !!mine && mine.items.length === 1 && mine.items[0].href === WORKFLOW_BOARD[k],
     mine ? mine.items.map(i => i.href) : subs.map(x => x.name))
  ck(`E6.${k}  ...and its group really carries a /hub/ entry for that door to render on`,
     !!group && group.items.some(it => String(it.href || '').startsWith('/hub/')))
}

console.log(`\n${pass} passed / ${fail} failed`)
process.exit(fail ? 1 : 0)
