// ── PROOF: the tiled landing's one home (frontend/src/lib/landing-tiles.ts, index §CORE-56) ──────
//
// Owner 2026-11-29: *"make the landing page of the app.metricspro.com as tiled instead of the
// modules on the left and data on the right … a checkbox against each module on the left will either
// display that tile or hide that tile to reduce clutter"*.
//
// This drives the REAL shipped module (see ts_import.mjs for why there is no re-implementation here)
// over synthetic shapes AND over the REAL NAV of every house business type, so the invariants below
// are checked against what every tenant actually gets:
//
//   A  the preference normalizer refuses everything it is not
//   B  a tile is never a dead card, and a module's own dashboard is its first door
//   C  hiding is per MODULE and per USER, and a module hidden still offers its checkbox
//   D  a NEW module is shown by default — hiding is opt-in, so a shipped module cannot vanish
//   E  nothing but the caller's own gated items can reach a tile (the cross-tenant property)
//   F  no tile href is a permission PATTERN (§CORE-33.2's defect, asserted over the real NAV)
//   G  the sidebar's rail mode (lib/sidebar-mode.ts) — pinned / hover-peek / narrow
//
// Run: node prove_landing_tiles.mjs
import { readFileSync } from 'node:fs'
import { importSrc } from './ts_import.mjs'

const L = await importSrc('@/lib/landing-tiles')
const S = await importSrc('@/lib/sidebar-mode')

let pass = 0, fail = 0
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b)
function ok(name, cond) { if (cond) pass++; else { fail++; console.log('  FAIL:', name) } }

// ── A. the preference normalizer ─────────────────────────────────────────────────────────────────
const D = L.LANDING_PREF_DEFAULT
ok('A1 default shows every module', eq(D.hidden_modules, []))
ok('A2 default sidebar is pinned open (today\'s behaviour)', D.sidebar_pinned === true)
ok('A3 null normalizes to the default', eq(L.normalizeLandingPref(null), D))
ok('A4 a string normalizes to the default', eq(L.normalizeLandingPref('Commissions'), D))
ok('A5 a list in the wrong place is dropped', eq(L.normalizeLandingPref({ hidden_modules: 'Finance' }), D))
ok('A6 non-string members are dropped', eq(
  L.normalizeLandingPref({ hidden_modules: ['Finance', 7, null, '', '  ', { x: 1 }] }).hidden_modules,
  ['Finance']))
ok('A7 duplicates fold, order kept', eq(
  L.normalizeLandingPref({ hidden_modules: ['B', 'A', 'B'] }).hidden_modules, ['B', 'A']))
ok('A8 sidebar_pinned must be a real boolean', L.normalizeLandingPref({ sidebar_pinned: 'no' }).sidebar_pinned === true
  && L.normalizeLandingPref({ sidebar_pinned: false }).sidebar_pinned === false)
ok('A9 unknown keys never survive — this is a declared preference, not a blob store',
  eq(Object.keys(L.normalizeLandingPref({ evil: 1, hidden_modules: [] })).sort(), ['hidden_modules', 'sidebar_pinned']))
ok('A10 an absurd list is bounded', L.normalizeLandingPref(
  { hidden_modules: Array.from({ length: 5000 }, (_, i) => 'G' + i) }).hidden_modules.length <= 500)
ok('A11 normalizing is idempotent', eq(
  L.normalizeLandingPref(L.normalizeLandingPref({ hidden_modules: ['A', 'A'], sidebar_pinned: false })),
  { hidden_modules: ['A'], sidebar_pinned: false }))
ok('A12 the stored key is named once', L.LANDING_PREF_KEY === 'landing')
ok('A13 the landing route is named once', L.LANDING_PAGE === '/home')

// ── B. a tile is never a dead card ───────────────────────────────────────────────────────────────
const mod = (group, items, door = null, label = group, icon = '🧩') => ({ group, label, icon, door, items })
const it = (href, label) => ({ href, label, icon: '📄' })

const mods = [
  mod('Commissions', [it('/commcalc/kpi', 'KPI Metrics'), it('/commcalc/targets', 'Targets')], '/hub/commissions'),
  mod('Finance', [it('/accounts', 'Accounts')]),
  mod('Empty', []),                      // gated down to nothing
  mod('DoorOnly', [], '/hub/dooronly'),  // only its dashboard survived the gate
]
const tiles = L.moduleTiles(mods, D)
ok('B1 a module with no page and no dashboard produces no tile',
  !tiles.some(t => t.title === 'Empty'))
ok('B2 a module with only its dashboard still gets a tile',
  tiles.some(t => t.title === 'DoorOnly'))
ok('B3 tiles keep the nav order they were given',
  eq(tiles.map(t => t.title), ['Commissions', 'Finance', 'DoorOnly']))
const comm = tiles.find(t => t.title === 'Commissions')
ok('B4 the module\'s own dashboard is the FIRST interior link', comm.items[0].href === '/hub/commissions')
ok('B5 the dashboard link says what it opens', /Commissions/.test(comm.items[0].label))
ok('B6 the dashboard is not duplicated among the pages',
  comm.items.filter(i => i.href === '/hub/commissions').length === 1)
ok('B7 every page the caller gated in is on the tile',
  eq(comm.items.slice(1).map(i => i.href), ['/commcalc/kpi', '/commcalc/targets']))
ok('B8 a one-link tile is still a tile (HubTiles opens it directly)',
  tiles.find(t => t.title === 'Finance').items.length === 1)
ok('B9 a tile carries a description built from its own pages',
  typeof comm.desc === 'string' && comm.desc.length > 0 && comm.desc.includes('KPI Metrics'))
ok('B10 a tile carries its module\'s icon', comm.icon === '🧩')
ok('B11 the tile title is the DISPLAYED label, never the house group name',
  L.moduleTiles([mod('Commissions', [it('/commcalc', 'Dashboard')], null, 'Payouts')], D)[0].title === 'Payouts')

// ── C. hiding is per module, per user ────────────────────────────────────────────────────────────
const hid = L.normalizeLandingPref({ hidden_modules: ['Finance'] })
ok('C1 a hidden module has no tile', !L.moduleTiles(mods, hid).some(t => t.title === 'Finance'))
ok('C2 hiding one module leaves the others alone',
  eq(L.moduleTiles(mods, hid).map(t => t.title), ['Commissions', 'DoorOnly']))
ok('C3 the hidden module still offers its checkbox, so it can come back',
  L.moduleChoices(mods, hid).some(c => c.group === 'Finance' && c.shown === false))
ok('C4 a module with no tile of its own offers no checkbox — there is nothing to show',
  !L.moduleChoices(mods, hid).some(c => c.group === 'Empty'))
ok('C5 the checkbox is keyed on the HOUSE group name, not the tenant\'s nickname',
  L.moduleChoices([mod('Commissions', [it('/commcalc', 'D')], null, 'Payouts')], D)[0].group === 'Commissions')
ok('C6 the checkbox shows the tenant\'s own wording',
  L.moduleChoices([mod('Commissions', [it('/commcalc', 'D')], null, 'Payouts')], D)[0].label === 'Payouts')
ok('C7 hiding does not mutate the preference it was given', (() => {
  const before = JSON.stringify(hid)
  L.setModuleShown(hid, 'Commissions', false)
  return JSON.stringify(hid) === before
})())
ok('C8 turning a module off adds exactly it',
  eq(L.setModuleShown(D, 'Finance', false).hidden_modules, ['Finance']))
ok('C9 turning it back on removes exactly it',
  eq(L.setModuleShown(hid, 'Finance', true).hidden_modules, []))
ok('C10 turning off twice is still once',
  eq(L.setModuleShown(L.setModuleShown(D, 'F', false), 'F', false).hidden_modules, ['F']))
ok('C11 turning on a module that was never off changes nothing',
  eq(L.setModuleShown(D, 'F', true), D))
ok('C12 the sidebar switch and the landing read ONE answer', (() => {
  const p = L.setModuleShown(D, 'Finance', false)
  const shownOnLanding = L.moduleTiles(mods, p).some(t => t.title === 'Finance')
  const checkedInSidebar = L.moduleChoices(mods, p).find(c => c.group === 'Finance').shown
  return shownOnLanding === checkedInSidebar
})())

// ── D. a NEW module is shown by default ──────────────────────────────────────────────────────────
ok('D1 an unknown module is shown (hiding is opt-in)', L.moduleShown(hid, 'ShippedYesterday') === true)
ok('D2 a module shipped after the user saved a preference appears on the landing',
  L.moduleTiles([...mods, mod('ShippedYesterday', [it('/new', 'New')])], hid)
    .some(t => t.title === 'ShippedYesterday'))

// ── E. nothing but the caller's own gated items can reach a tile ─────────────────────────────────
const everyHref = L.moduleTiles(mods, D).flatMap(t => t.items.map(i => i.href))
const offered = new Set([...mods.flatMap(m => m.items.map(i => i.href)), ...mods.map(m => m.door).filter(Boolean)])
ok('E1 every tile href was handed in by the caller — the gate is the only source',
  everyHref.every(h => offered.has(h)))
ok('E2 a module the caller did not hand in cannot appear',
  !L.moduleTiles(mods, D).some(t => t.title === 'Another Tenant'))
ok('E3 two viewers of the same module see only their own gated pages', (() => {
  const admin = L.moduleTiles([mod('M', [it('/a', 'A'), it('/b', 'B')])], D)[0]
  const rep = L.moduleTiles([mod('M', [it('/a', 'A')])], D)[0]
  return admin.items.length === 2 && rep.items.length === 1 && rep.items[0].href === '/a'
})())

// ── F. a tile href is an ADDRESS, never a permission pattern (§CORE-33.2) ────────────────────────
ok('F1 isAddress refuses a pattern', L.isAddress('/employee/**') === false && L.isAddress('/my/**') === false)
ok('F2 isAddress refuses a relative or absolute URL', L.isAddress('commcalc') === false
  && L.isAddress('https://example.com/x') === false && L.isAddress('') === false)
ok('F3 isAddress accepts a real page', L.isAddress('/commcalc/kpi') === true && L.isAddress('/') === true)
ok('F4 isAddress accepts a declared deep link', L.isAddress('/hr?tab=employees') === true)
ok('F5 a pattern handed in is DROPPED rather than published as a link',
  !L.moduleTiles([mod('M', [it('/ok', 'Ok'), it('/bad/**', 'Bad')])], D)[0].items.some(i => i.href.includes('*')))
ok('F6 a module left with nothing but patterns produces no tile',
  L.moduleTiles([mod('M', [it('/bad/**', 'Bad')])], D).length === 0)
ok('F7 a pattern as the DOOR is refused too',
  !L.moduleTiles([mod('M', [it('/ok', 'Ok')], '/hub/**')], D)[0].items.some(i => i.href.includes('*')))

// ── THE REAL NAV, every house business type ──────────────────────────────────────────────────────
// Parsed out of rbac.ts the way harness_nav_reachability.parse_nav does (the traps are documented in
// the memory note nav-parse-traps-in-rbac-ts: split on the group headers, and append a newline so the
// last row of every group survives).
const RB = readFileSync(new URL('./src/lib/rbac.ts', import.meta.url), 'utf8')
const navBlock = RB.slice(RB.indexOf('export const NAV'), RB.indexOf('\n]\n', RB.indexOf('export const NAV')))
const realGroups = navBlock.split("\n  { group: '").slice(1).map(chunk => {
  const group = chunk.slice(0, chunk.indexOf("'"))
  const items = [...(chunk + '\n').matchAll(/href: '([^']+)'/g)].map(m => ({ href: m[1], label: m[1], icon: '📄' }))
  return { group, items }
})
ok('G0 the real NAV parsed', realGroups.length > 10
  && realGroups.reduce((n, g) => n + g.items.length, 0) === [...navBlock.matchAll(/href: '([^']+)'/g)].length)
const realMods = realGroups.map(g => ({
  group: g.group, label: g.group, icon: '📄',
  door: g.items.find(i => i.href.startsWith('/hub/'))?.href || null,
  items: g.items.filter(i => !i.href.startsWith('/hub/')),
}))
const realTiles = L.moduleTiles(realMods, D)
ok('F8 NOT ONE href in the whole real NAV is a pattern — so no module tile can be a dead link',
  realTiles.flatMap(t => t.items).every(i => L.isAddress(i.href)))
ok('F9 every real module with a page gets a tile',
  realTiles.length === realMods.filter(m => m.items.length || m.door).length)
ok('F10 every real tile has at least one way in', realTiles.every(t => t.items.length >= 1))
ok('F11 a real module that declares a dashboard leads with it',
  realMods.filter(m => m.door).every(m => realTiles.find(t => t.title === m.group).items[0].href === m.door))
ok('F12 hiding every real module leaves an empty landing, not a broken one',
  L.moduleTiles(realMods, L.normalizeLandingPref({ hidden_modules: realMods.map(m => m.group) })).length === 0)
ok('F13 every real module offers a checkbox', L.moduleChoices(realMods, D).length === realTiles.length)

// ── G. the sidebar's rail mode ───────────────────────────────────────────────────────────────────
ok('G1 pinned open is the full menu', S.sidebarRail(true, false, false) === false)
ok('G2 unpinned and not hovered is the icon rail', S.sidebarRail(false, false, false) === true)
ok('G3 hovering an unpinned rail opens it', S.sidebarRail(false, true, false) === false)
ok('G4 leaving it closes it again', S.sidebarRail(false, false, false) === true)
ok('G5 hovering a PINNED menu changes nothing', S.sidebarRail(true, true, false) === false)
ok('G6 a narrow screen NEVER shows the rail — it opens the full, labelled menu over the page (§CORE-25)',
  [[true, true], [false, false], [false, true], [true, false]].every(([p, k]) => S.sidebarRail(p, k, true) === false))
ok('G7 the default is today\'s behaviour: open', S.sidebarRail(D.sidebar_pinned, false, false) === false)

console.log(`\nprove_landing_tiles: ${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
