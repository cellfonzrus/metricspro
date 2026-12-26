// ── THE TABLE SCROLL LOCK (index §CORE-100) ────────────────────────────────────────────────────────
//
// OWNER REPORT 2026-12-17: *"for all tabels which have employee data and it goes beyond the screen
// size the scroll bar should be seen on teh screen, right now we have to scroll down and moeve the
// bar from left to right ot top to bottom, first find all tables which need this and then apply that
// to all tables"*.
//
// OWNER REPORT 2026-12-26, on /commcalc/gp (§CORE-100.7): *"the stores are the bottom need hard
// scrolling they are not displayed as you gp down, they appear one by one from nbottom to utop when
// scrolled"*. The first answer sized the box from the table's OWN TOP, which on that page left it
// 121px tall — two stores — and left the document SHORTER THAN THE WINDOW, so the page could not be
// scrolled and the box could never grow. The height is the window's now, and §A/§H below fail the
// build if a position ever gets back into it.
//
// The same thing was reported on 2026-09-24 and answered with a CSS class a page has to ask for by
// name. Measured on 2026-12-17: 624 tables in 290 files, 93 asking. That is why it came back, and it
// is why this file exists — not to check the fix, but to make the fix impossible to un-wire:
//
//   §A  the geometry is right, and takes NO position (the 2026-12-26 correction)
//   §B  the right element becomes the box, and a nested table does not get a second one
//   §C  the sweep marks and caps, is idempotent, and the author's ceiling survives its own writes
//       (the regression that was MEASURED in a real browser: held in a map, a 121px box could never
//        grow back to the 531px that was available after scrolling)
//   §D  the control is mounted ONCE, in the root layout, and nothing else measures a table
//   §E  the stylesheet keys off the box, not an opt-in class, and spells no height of its own
//   §F  no page carries a scroll box of its own — the second copy this change deleted 310 of
//   §H  nothing reads a table's position to size it, and nothing re-sizes on scroll
//   §G  negative controls: every section above can go red
//
// Drives the REAL shipped module (ts_import.mjs explains why there is no re-implementation here).
// Text + logic only, Node 22, no npm install — CI has no browser. The browser MEASUREMENT that
// produced the numbers quoted above is recorded in docs/SYSTEM_DATA_FLOW_INDEX.md §CORE-100.
// Run: node prove_table_scroll.mjs
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { importSrc } from './ts_import.mjs'

const T = await importSrc('@/lib/table-scroll')

let pass = 0
const fails = []
const check = (name, ok, detail) => {
  if (ok) { pass++; console.log('  ok  ' + name) }
  else { fails.push(name); console.log('  FAIL ' + name + (detail === undefined ? '' : '  → ' + JSON.stringify(detail))) }
}

const SRC = join(import.meta.dirname, 'src')
const CSS = readFileSync(join(SRC, 'app/globals.css'), 'utf8')
const LAYOUT = readFileSync(join(SRC, 'app/layout.tsx'), 'utf8')
const GUARD = readFileSync(join(SRC, 'components/TableScrollGuard.tsx'), 'utf8')

function walk(dir, out = []) {
  for (const e of readdirSync(dir)) {
    const p = join(dir, e)
    if (statSync(p).isDirectory()) walk(p, out)
    else if (p.endsWith('.tsx') || p.endsWith('.ts')) out.push(p)
  }
  return out
}
const FILES = walk(SRC)

// COMMENT STRIP, AND THE ORDER MATTERS. Line comments go FIRST: this file's own headers talk about
// `100vh - 220px` and `overflowX: 'auto'` in prose, and a check that reads them finds the very thing
// it forbids — or worse, a `/* */` stripped first swallows a `//` line that mentioned `*/` and takes
// a hundred real lines with it. (See the comment-strip-order trap, §I-G2 of the theme lock.)
const code = text => text.replace(/^\s*\/\/.*$/gm, '').replace(/\/\*[\s\S]*?\*\//g, '')

// ─── §A the geometry ──────────────────────────────────────────────────────────────────────────────
console.log('§A the geometry — one window, and no position in it')
const H = vh => T.scrollBoxMaxHeight(vh)
check('A1 a box gets the window, less the gutter', H(800) === 800 - T.BOTTOM_GUTTER_PX, H(800))
check('A2 it is never taller than the window — the bar is at most one page-scroll away, never at the '
  + 'far end of a 300-row table', H(800) <= 800 && H(600) <= 600)
check('A3 a smaller window gives a smaller box', H(600) === 600 - T.BOTTOM_GUTTER_PX, H(600))
check('A4 a window smaller than the gutter gives nothing, not a negative box', H(8) === 0, H(8))
// THE 2026-12-26 CORRECTION, pinned: a height measured from the box's own top moves that top (the box
// is what gives the page its height), so the measurement has no fixed point. Measured in Chromium:
// 521, 507, 493, 479, 465, 451 on successive passes, and 321 <-> 784 <-> 321 at the threshold.
check('A5 the height takes NO position — its input was its own output', T.scrollBoxMaxHeight.length <= 2,
  T.scrollBoxMaxHeight.length)
check('A6 …and the same window always gives the same answer, however the page has moved',
  new Set([H(800), H(800), H(800)]).size === 1)
check('A7 the module exports no floor to squeeze a box towards any more',
  !('MIN_BOX_PX' in T) && !('READABLE_BOX_PX' in T), Object.keys(T))
check('A8 the page may only ever be SHORTENED by this control, never stretched',
  T.effectiveMaxHeight(600, 260) === 260 && T.effectiveMaxHeight(200, 260) === 200)
check('A9 …and a page that declared no ceiling gets the measured one',
  T.effectiveMaxHeight(600, null) === 600)
check('A10 a resolved length reads back; "none" and junk do not',
  T.parseMaxHeightPx('420px') === 420 && T.parseMaxHeightPx('none') === null &&
  T.parseMaxHeightPx('70vh') === null && T.parseMaxHeightPx('') === null)

// ─── §B which element becomes the box ─────────────────────────────────────────────────────────────
console.log('§B which element becomes the box')
const node = (tagName, parentElement = null, attrs = {}) => ({
  tagName, parentElement, attrs,
  hasAttribute(n) { return n in this.attrs },
  getAttribute(n) { return n in this.attrs ? this.attrs[n] : null },
  setAttribute(n, v) { this.attrs[n] = v },
  style: { maxHeight: '' },
  rect: { top: 0 },
  getBoundingClientRect() { return this.rect },
})
const body = node('BODY')
const card = node('DIV', body)
const table = node('TABLE', card)
check('B1 the box is the table\'s own parent — where every page already puts the wrapper',
  T.scrollBoxFor(table) === card)
check('B2 a table with no parent is left alone', T.scrollBoxFor(node('TABLE')) === null)
const outerBox = node('DIV', body, { [T.TABLE_SCROLL_ATTR]: '' })
const td = node('TD', node('TR', node('TBODY', node('TABLE', outerBox))))
check('B3 a NESTED table gets no box of its own — a <td> is not a scroll box',
  T.scrollBoxFor(node('TABLE', td)) === null)
const inner = node('DIV', td)
check('B4 …nor does a div inside that <td>: the outer table\'s box already scrolls it',
  T.scrollBoxFor(node('TABLE', inner)) === null)
const nestedCard = node('DIV', outerBox)
check('B5 a box inside a box is refused — one box per table',
  T.scrollBoxFor(node('TABLE', nestedCard)) === null)

// ─── §C the sweep ─────────────────────────────────────────────────────────────────────────────────
console.log('§C the sweep marks, caps, and remembers the page\'s own ceiling')
function fakeDoc(tables) { return { querySelectorAll: () => tables } }
const b1 = node('DIV', body); const t1 = node('TABLE', b1)
let reads = 0
const readCss = () => { reads++; return 'none' }
const touched = T.applyTableScrollBoxes(fakeDoc([t1]), 800, readCss)
check('C1 the box is marked, so the stylesheet can make it scroll', b1.hasAttribute(T.TABLE_SCROLL_ATTR))
check('C2 …and capped at one window', b1.style.maxHeight === `${800 - T.BOTTOM_GUTTER_PX}px`, b1.style.maxHeight)
check('C3 the sweep reports what it touched', touched.length === 1 && touched[0] === b1)
const before = b1.style.maxHeight
T.applyTableScrollBoxes(fakeDoc([t1]), 800, readCss)
check('C4 running it again changes nothing — a style write that wakes its own observer is a loop',
  b1.style.maxHeight === before && reads === 1, { reads })
// THE MEASURED REGRESSION. The browser reports OUR height once we have written one, so a control
// that asks a second time reads its own answer back as the page's ceiling and is stuck with it.
T.applyTableScrollBoxes(fakeDoc([t1]), 600, el => el.style.maxHeight || 'none')
check('C5 a resized window re-caps the box — the ceiling is the PAGE\'s, read once',
  b1.style.maxHeight === `${600 - T.BOTTOM_GUTTER_PX}px`, b1.style.maxHeight)
check('C6 …and the page\'s own ceiling is remembered on the element, not in a map a remount replaces',
  b1.getAttribute(T.TABLE_SCROLL_CAP_ATTR) === 'none')
const b2 = node('DIV', body); const t2 = node('TABLE', b2)
T.applyTableScrollBoxes(fakeDoc([t2]), 800, () => '260px')
check('C7 a page that asked for a SHORT box keeps it — a preview is not a mistake to correct',
  b2.style.maxHeight === '260px', b2.style.maxHeight)
const b3 = node('DIV', body)
const r = T.applyTableScrollBoxes(fakeDoc([node('TABLE', b3), node('TABLE', b3)]), 800, () => 'none')
check('C8 two tables in one box measure it once', r.length === 1)
check('C9 nothing on the page means nothing written', T.applyTableScrollBoxes(fakeDoc([]), 800, () => 'none').length === 0)

// ─── §D mounted once, and nothing else measures a table ───────────────────────────────────────────
console.log('§D one control, mounted once')
check('D1 the root layout mounts it — one mount covers /portal, /employee, /onboard and the shell',
  /<TableScrollGuard\s*\/>/.test(LAYOUT))
// A test mounts it on purpose; what must not happen twice is a mount in the SHIPPED tree.
const mounts = FILES.filter(f => !/\.test\.tsx?$/.test(f) && /<TableScrollGuard\s*\/>/.test(code(readFileSync(f, 'utf8'))))
check('D2 …exactly once, nowhere else', mounts.length === 1, mounts.map(f => f.slice(SRC.length)))
check('D3 the control holds no geometry of its own — it decides WHEN, the one home decides WHAT',
  !/\b\d+vh|innerHeight\s*[-*/]|Math\.(min|max|round)/.test(code(GUARD)))
check('D4 it observes children, never attributes — observing its own writes is the loop',
  /childList: true, subtree: true/.test(code(GUARD)) && !/attributes:\s*true/.test(code(GUARD)))
// The one home does the sweep and the control calls it; anybody else walking the document's tables
// is a second answer to the same question.
const SWEEP_HOMES = [join(SRC, 'lib/table-scroll.ts'), join(SRC, 'components/TableScrollGuard.tsx')]
const otherSweeps = FILES.filter(f => !SWEEP_HOMES.includes(f) && !/\.test\.tsx?$/.test(f) &&
  /querySelectorAll\(\s*['"]table/.test(code(readFileSync(f, 'utf8'))))
check('D5 no second sweep of the document\'s tables', otherSweeps.length === 0, otherSweeps)

// ─── §E the stylesheet ────────────────────────────────────────────────────────────────────────────
console.log('§E the stylesheet keys off the box, not an opt-in class')
const RULE = /\[data-table-scroll\],\s*\n\.table-wrapper \{([^}]*)\}/.exec(CSS)
check('E1 the attribute and the legacy class are ONE rule, so the two cannot drift', !!RULE)
check('E2 …and that rule is what makes the box scroll', !!RULE && /overflow:\s*auto/.test(RULE[1]))
check('E3 the stylesheet spells NO height for a table box — a constant is a guess about the page',
  !!RULE && !/max-height/.test(RULE[1]))
check('E4 the sticky header follows the same two selectors, in one rule',
  /\[data-table-scroll\] thead th,\s*\n\.table-wrapper thead th \{[^}]*position: sticky/.test(CSS))
check('E5 the old constant is gone from the stylesheet', !/calc\(100vh - 220px\)/.test(CSS))
check('E6 printing is not a window — the cap is lifted there',
  /@media print \{[\s\S]{0,200}max-height: none/.test(CSS))

// ─── §F no page keeps a scroll box of its own ─────────────────────────────────────────────────────
console.log('§F no page keeps a scroll box of its own')
// A page MAY still scroll something that is not a table (a kanban board, a tab strip, a chart strip)
// and a MODAL may cap itself — a dialog's height is the dialog's business. What is forbidden is a
// page answering "how tall may a table box be / does it scroll", which is this module's question.
const OWN_BOX = /(overflowX:\s*'auto'|overflow:\s*'auto'|maxHeight:\s*'calc\(100vh[^']*'|maxHeight:\s*'\d+vh')/g
function holdsATable(text) {
  let depth = 0
  for (const m of text.matchAll(/<table\b|<div\b|<\/div>/g)) {
    if (m[0] === '<table') return true
    if (m[0] === '<div') depth++
    else if (--depth < 0) return false
  }
  return false
}
function ownBoxes(file) {
  const src = code(readFileSync(file, 'utf8'))
  const hits = []
  for (const m of src.matchAll(OWN_BOX)) {
    const gt = src.indexOf('>', m.index)
    if (gt === -1 || !holdsATable(src.slice(gt + 1, gt + 6000))) continue
    const tag = src.slice(src.lastIndexOf('<', m.index), m.index)
    if (/position:\s*'fixed'/.test(tag)) continue        // a dialog, not a table box
    hits.push(`${file.slice(SRC.length + 1)}:${src.slice(0, m.index).split('\n').length}`)
  }
  return hits
}
// Every entry here is a MODAL or overlay whose own height is its own business; each still gets the
// measured cap on the box INSIDE it, because the sweep reads the DOM, not this list.
const ALLOWED = new Set(JSON.parse(readFileSync(join(import.meta.dirname, 'table_scroll_allowlist.json'), 'utf8')))
const own = FILES.flatMap(ownBoxes)
const unlisted = own.filter(h => !ALLOWED.has(h))
check('F1 no page outside the allowlist answers "how tall is a table box" for itself',
  unlisted.length === 0, unlisted.slice(0, 12))
check('F2 the allowlist is not stale — every entry is still a real site',
  [...ALLOWED].every(a => own.includes(a)), [...ALLOWED].filter(a => !own.includes(a)))
check('F3 the two shared table components carry no height of their own',
  !/maxHeight/.test(readFileSync(join(SRC, 'components/ReportShell.tsx'), 'utf8')
    .split('className="table-wrapper"')[1]?.slice(0, 200) ?? '') &&
  !/maxHeight\?: string/.test(readFileSync(join(SRC, 'components/DataGrid.tsx'), 'utf8')))

// ─── §H no position goes into a table's height, and nothing re-sizes on scroll ────────────────────
console.log('§H no position goes into a table\'s height')
const HOME = readFileSync(join(SRC, 'lib/table-scroll.ts'), 'utf8')
check('H1 the one home reads no element geometry — that read is what had no fixed point',
  !/getBoundingClientRect/.test(code(HOME)))
check('H2 the control does not re-measure on scroll — a shrinking box clamps the scroll that moved it',
  !/addEventListener\(\s*'scroll'/.test(code(GUARD)))
check('H3 …and still re-measures on the two things that DO change the answer: the window and new rows',
  /addEventListener\('resize'/.test(code(GUARD)) && /new MutationObserver/.test(code(GUARD)))
check('H4 no page sizes a table box from a measured position of its own',
  FILES.filter(f => !SWEEP_HOMES.includes(f) && !/\.test\.tsx?$/.test(f) &&
    /getBoundingClientRect\(\)[\s\S]{0,80}maxHeight|maxHeight[\s\S]{0,80}getBoundingClientRect\(\)/.test(code(readFileSync(f, 'utf8')))).length === 0)

// ─── §G negative controls ─────────────────────────────────────────────────────────────────────────
console.log('§G negative controls — each sweep above can go red')
check('G1 §A would catch a box taller than the window it is drawn in',
  !(H(800) > 800))
check('G2 §B would catch a <td> being taken for a scroll box',
  T.scrollBoxFor(node('TABLE', node('TD', node('TR', node('TABLE', body))))) === null &&
  T.scrollBoxFor(node('TABLE', node('SECTION', body))) !== null)
check('G3 §C would catch a ceiling re-read from our own write',
  (() => { const b = node('DIV', body); const t = node('TABLE', b)
    T.applyTableScrollBoxes(fakeDoc([t]), 800, () => 'none'); const first = b.style.maxHeight
    T.applyTableScrollBoxes(fakeDoc([t]), 500, () => 'none')
    return b.style.maxHeight !== first })())
check('G4 §E reads the real stylesheet, not a name it hopes is there',
  CSS.includes('[data-table-scroll]') && CSS.length > 5000)
check('G5 §F\'s scanner really fires on a planted copy',
  (() => {
    const planted = `<div style={{ overflowX: 'auto' }}>\n<table><tr><td>x</td></tr></table>\n</div>`
    const m = [...planted.matchAll(OWN_BOX)]
    return m.length === 1 && holdsATable(planted.slice(planted.indexOf('>', m[0].index) + 1))
  })())
check('G6 …and does NOT fire on a scroll box with no table in it',
  (() => {
    const kanban = `<div style={{ overflowX: 'auto' }}>\n<div>column</div>\n</div>`
    const m = [...kanban.matchAll(OWN_BOX)]
    return m.length === 1 && !holdsATable(kanban.slice(kanban.indexOf('>', m[0].index) + 1))
  })())

check('G7 §H\'s sweeps really fire on a planted position read',
  /getBoundingClientRect/.test("const h = el.getBoundingClientRect().top") &&
  /addEventListener\(\s*'scroll'/.test("window.addEventListener('scroll', schedule)"))

console.log(`\n${pass} checks passed, ${fails.length} failed`)
if (fails.length) { console.log('FAILED:\n  ' + fails.join('\n  ')); process.exit(1) }
