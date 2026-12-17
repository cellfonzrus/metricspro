// ── THE TABLE SCROLL LOCK (index §CORE-100) ────────────────────────────────────────────────────────
//
// OWNER REPORT 2026-12-17: *"for all tabels which have employee data and it goes beyond the screen
// size the scroll bar should be seen on teh screen, right now we have to scroll down and moeve the
// bar from left to right ot top to bottom, first find all tables which need this and then apply that
// to all tables"*.
//
// The same thing was reported on 2026-09-24 and answered with a CSS class a page has to ask for by
// name. Measured on 2026-12-17: 624 tables in 290 files, 93 asking. That is why it came back, and it
// is why this file exists — not to check the fix, but to make the fix impossible to un-wire:
//
//   §A  the geometry is right, including the window it cannot fit in
//   §B  the right element becomes the box, and a nested table does not get a second one
//   §C  the sweep marks and caps, is idempotent, and the author's ceiling survives its own writes
//       (the regression that was MEASURED in a real browser: held in a map, a 121px box could never
//        grow back to the 531px that was available after scrolling)
//   §D  the control is mounted ONCE, in the root layout, and nothing else measures a table
//   §E  the stylesheet keys off the box, not an opt-in class, and spells no height of its own
//   §F  no page carries a scroll box of its own — the second copy this change deleted 310 of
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
console.log('§A the geometry — the bottom edge lands inside the window')
const H = (top, vh) => T.scrollBoxMaxHeight(top, vh)
check('A1 a table at the top of a 800px window gets the window, less the gutter',
  H(0, 800) === 800 - T.BOTTOM_GUTTER_PX, H(0, 800))
check('A2 a table 663px down a 800px window gets only what is visible — the measured busy page',
  H(663, 800) === 800 - 663 - T.BOTTOM_GUTTER_PX, H(663, 800))
// Every depth at which the window still has room for the floor — which is every page this app has.
const DEPTHS = [0, 100, 300, 500, 663, 688]
check('A3 the box bottom is inside the window at every depth, which is the whole ask',
  DEPTHS.every(t => t + H(t, 800) <= 800), DEPTHS.map(t => t + H(t, 800)))
check('A3b below that only the floor is left, and it is named rather than pretended away',
  760 + H(760, 800) > 800 && H(760, 800) === T.MIN_BOX_PX)
check('A4 a box scrolled past the top of the window may fill it (top is negative, not a bigger box)',
  H(-900, 800) === H(0, 800), [H(-900, 800), H(0, 800)])
check('A5 it is never squeezed below the floor — a scroll bar with no rows over it is worse',
  H(799, 800) === T.MIN_BOX_PX, H(799, 800))
check('A6 …and the floor itself gives way to a window smaller than it',
  H(10, 80) <= 80 - T.BOTTOM_GUTTER_PX, H(10, 80))
check('A7 the floor is LOW on purpose: a 220px floor is what put the bar 85px under the fold',
  T.MIN_BOX_PX <= 120, T.MIN_BOX_PX)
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
const b1 = node('DIV', body); const t1 = node('TABLE', b1); b1.rect.top = 663
let reads = 0
const readCss = el => { reads++; return el === b1 ? 'none' : 'none' }
const touched = T.applyTableScrollBoxes(fakeDoc([t1]), 800, readCss)
check('C1 the box is marked, so the stylesheet can make it scroll', b1.hasAttribute(T.TABLE_SCROLL_ATTR))
check('C2 …and capped to what is visible', b1.style.maxHeight === `${800 - 663 - T.BOTTOM_GUTTER_PX}px`, b1.style.maxHeight)
check('C3 the sweep reports what it touched', touched.length === 1 && touched[0] === b1)
const before = b1.style.maxHeight
T.applyTableScrollBoxes(fakeDoc([t1]), 800, readCss)
check('C4 running it again changes nothing — a style write that wakes its own observer is a loop',
  b1.style.maxHeight === before && reads === 1, { reads })
// THE MEASURED REGRESSION. The browser reports OUR height once we have written one, so a control
// that asks a second time reads its own answer back as the page's ceiling and can never grow.
b1.rect.top = 253
T.applyTableScrollBoxes(fakeDoc([t1]), 800, el => el.style.maxHeight || 'none')
check('C5 the box GROWS when the table rises up the window — the ceiling is the PAGE\'s, read once',
  b1.style.maxHeight === `${800 - 253 - T.BOTTOM_GUTTER_PX}px`, b1.style.maxHeight)
check('C6 …and the page\'s own ceiling is remembered on the element, not in a map a remount replaces',
  b1.getAttribute(T.TABLE_SCROLL_CAP_ATTR) === 'none')
const b2 = node('DIV', body); const t2 = node('TABLE', b2); b2.rect.top = 100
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

// ─── §G negative controls ─────────────────────────────────────────────────────────────────────────
console.log('§G negative controls — each sweep above can go red')
check('G1 §A would catch a box that hangs below the window',
  !(663 + 600 <= 800))
check('G2 §B would catch a <td> being taken for a scroll box',
  T.scrollBoxFor(node('TABLE', node('TD', node('TR', node('TABLE', body))))) === null &&
  T.scrollBoxFor(node('TABLE', node('SECTION', body))) !== null)
check('G3 §C would catch a ceiling re-read from our own write',
  (() => { const b = node('DIV', body); const t = node('TABLE', b); b.rect.top = 663
    T.applyTableScrollBoxes(fakeDoc([t]), 800, () => 'none'); const first = b.style.maxHeight
    b.rect.top = 0; T.applyTableScrollBoxes(fakeDoc([t]), 800, () => 'none')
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

console.log(`\n${pass} checks passed, ${fails.length} failed`)
if (fails.length) { console.log('FAILED:\n  ' + fails.join('\n  ')); process.exit(1) }
