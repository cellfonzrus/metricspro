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
const WORKFLOW_GROUP = {
  employee_setup: 'Workforce',
  schedule_week: 'Workforce',
  payroll_run: 'Payroll & HR',
}
const WORKFLOW_HUB = {
  employee_setup: '/storeops',
  schedule_week: '/storeops',
  payroll_run: '/payroll',
}
const WORKFLOW_BOARD = {
  employee_setup: '/storeops/setup/employee-workflow',
  schedule_week: '/storeops/schedule-workflow',
  payroll_run: '/storeops/payroll-workflow',
}
const WORKFLOW_TILE = {
  employee_setup: 'Employee Setup Workflow',
  schedule_week: 'Scheduling Workflow',
  payroll_run: 'Payroll Run Workflow',
}

// Every NAV row that declares itself a guided workflow, with the group it sits in.
const rows = []
for (const g of R.NAV) for (const it of g.items) if ((it.workflow || '').trim()) rows.push({ group: g.group, ...it })

section('A. the declaration — one row per workflow, carrying the whole fact')
ck('A1  the workflow keys NAV declares are exactly the three indexed flows',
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
   rows.every(r => r.module === 'storeops' && eq(r.scopes, ['all', 'market'])),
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
ck('C1  each hub renders exactly the workflows its own group declares',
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
   Object.values(byHub).flat().length === rows.length)
ck('E3  the two hubs partition the workflows — none is in both, none in neither',
   eq(Object.values(byHub).flat().map(t => t.items[0].href).sort(),
      Object.values(WORKFLOW_BOARD).sort()))

console.log(`\n${pass} passed / ${fail} failed`)
process.exit(fail ? 1 : 0)
