// ── WHERE A TABLE'S SCROLL BAR SITS — the ONE home ────────────────────────────────────────────────
//
// OWNER REPORT 2026-12-17, verbatim: *"also for all tabels which have employee data and it goes
// beyond the screen size the scroll bar should be seen on teh screen, right now we have to scroll
// down and moeve the bar from left to right ot top to bottom, first find all tables which need this
// and then apply that to all tables"*.
//
// THE CLASS, NOT THE INSTANCE. The owner asked for this once before (2026-09-24) and it was answered
// with a CSS class, `.table-wrapper`, that a page has to opt into by name. Measured on 2026-12-17:
// 624 tables in 290 files, and only 93 of them say `table-wrapper`. 247 had copied an
// `overflowX: 'auto'` of their own — which scrolls sideways but leaves the bar at the bottom of the
// WHOLE table, the very thing being reported — and 284 had nothing at all. A fix every caller has to
// remember is not a fix; it is a list of callers who will forget. So the fact lives here, one
// control reads it for every table in the document, and no page opts in.
//
// SECOND COPY REMOVED IN THE SAME CHANGE: `.table-wrapper` had `max-height: calc(100vh - 220px)` and
// the two shared table components each overrode it with a `maxHeight` of their own (`70vh` in
// ReportShell, a prop default in DataGrid). All three were GUESSES about how far down the page a
// table starts. A guess is wrong exactly when the page is busy — filters, stat tiles, a chart — and a
// busy page is where the complaint comes from: a box 70% of the screen tall that starts 60% of the
// way down still puts its bottom edge, and therefore its horizontal scroll bar, under the fold.
// The distance from a table's own top to the bottom of the window is not a constant and cannot be
// written in a stylesheet; it is measured, here, per table.
//
// OWNER REPORT 2026-12-26, verbatim, on /commcalc/gp: *"the stores are the bottom need hard
// scrolling they are not displayed as you gp down, they appear one by one from nbottom to utop when
// scrolled"*. The box above had been measured from the table's OWN TOP, which on that page left it
// 121px tall — two stores — and left the document shorter than the window, so the page could not be
// scrolled and the box could never grow. The height is now the window's and takes no position at
// all; the reasoning, and the second defect that made a position unusable, is beside the geometry below.
//
// Pure geometry + pure element selection, no React and no DOM types, so `prove_table_scroll.mjs`
// drives this module exactly as it ships (see ts_import.mjs for why there is no second copy).

/** The attribute the one control marks a scroll box with. The stylesheet keys off it, so a box
 *  cannot be styled without having been measured, and cannot be measured without being styled. */
export const TABLE_SCROLL_ATTR = 'data-table-scroll'

/** Breathing room under the box so the scroll bar is not flush against the window edge. */
export const BOTTOM_GUTTER_PX = 16

/** Elements that are part of a table's own skeleton. A table inside one of these is a NESTED table;
 *  its scroll box is the outer table's box, never a `<td>`. */
const TABLE_PARTS = ['TABLE', 'THEAD', 'TBODY', 'TFOOT', 'TR', 'TD', 'TH', 'CAPTION', 'COLGROUP']

// ── WHY THE HEIGHT IS THE WINDOW'S AND NOT THE ROOM UNDER THE BOX ───────────────────────────────
//
// Nothing else is needed: the height is the WINDOW's, and this is the 2026-12-26 correction.
//
// THE FIRST ANSWER MEASURED THE BOX'S OWN TOP and gave it the room left under it (`viewport − top −
// gutter`), with a 96px floor. Two things were MEASURED wrong with that on the Gross Profit report,
// where the table is the last thing on the page:
//
// 1. **A shortening the page cannot undo is a dead end.** 663px down an 800px window the box took
//    121px — two stores — which made the whole document 759px tall. A document shorter than the
//    window cannot be scrolled, so the box could never grow back and the entire store list had to
//    be dragged through a two-row window a row at a time. That is the report.
// 2. **A height measured from a position CHANGES that position.** When the box is what gives the
//    page its height, shortening it shortens the document, which clamps the scroll position, which
//    moves the box's top, which shortens it again. Measured in Chromium at 1280×800: successive
//    passes gave 521, 507, 493, 479, 465, 451 — a creep — and at the threshold 321 ↔ 784 ↔ 321, a
//    flicker. A control whose input is its own output has no fixed point to measure.
//
// So the box's height no longer depends on where the box is. It is one window, less the gutter.
// The bar is then always REACHABLE rather than sometimes already visible: a box that is taller than
// the room under it always leaves the document taller than the window, so the page can scroll the
// table's top to the window's top, where the box's bottom edge — the bar — sits exactly at the
// window's bottom. Never taller than the window, so the bar is at most one screen away, instead of
// at the far end of a 300-row table, which is the 2026-12-17 report this must keep answering.

/**
 * How tall the scroll box may be: one window, less the gutter.
 *
 * TWO ASKS, AND WHERE THEY MEET. The bar should be on the screen (owner 2026-12-17) and the rows
 * should be on the screen (owner 2026-12-26). Shortening a box to the room visible under it serves
 * the first and defeats the second — and on a page whose table is the last element it defeats both,
 * because the document then stops being scrollable at all. Giving the box the window serves the
 * second and leaves the first one page-scroll away, which is the compromise the owner's own two
 * reports point at. It takes no position, by design: a height measured from a
 * position that the height itself moves has no fixed point (the section just above).
 *
 * @param viewportPx the window's inner height. MEASURED, not `100vh`: on a mobile browser `100vh` is
 *                   the large viewport, which is taller than the window with its chrome showing.
 */
export function scrollBoxMaxHeight(
  viewportPx: number,
  gutterPx: number = BOTTOM_GUTTER_PX,
): number {
  return Math.round(Math.max(0, viewportPx - gutterPx))
}

/** The minimum a node must offer for the selection below to be testable without a browser. */
export interface BoxNode {
  readonly tagName: string
  readonly parentElement: BoxNode | null
  hasAttribute(name: string): boolean
}

/**
 * Which element becomes the scroll box for this table: its own parent, which is where every page in
 * this app already puts the wrapper div.
 *
 * Returns null — meaning "leave this table alone" — when:
 *   • it has no parent element at all;
 *   • its parent is part of another table (a nested table: the outer box already scrolls it);
 *   • an ancestor is already a measured scroll box (one box per table, never a box in a box).
 */
export function scrollBoxFor(table: BoxNode): BoxNode | null {
  const parent = table.parentElement
  if (!parent) return null
  if (TABLE_PARTS.includes(parent.tagName.toUpperCase())) return null
  for (let n: BoxNode | null = parent; n; n = n.parentElement) {
    if (n !== parent && n.hasAttribute(TABLE_SCROLL_ATTR)) return null
    if (TABLE_PARTS.includes(n.tagName.toUpperCase())) return null
  }
  return parent
}

/**
 * The author's own ceiling still wins when it is SHORTER. A page that deliberately shows a small
 * preview box (a 260px sample of an uploaded file, a 420px tax-code picker) asked for that on
 * purpose, and a control that only knows about scroll bars must not inflate it. So this control may
 * only ever make a box SHORTER than the page asked for, never taller.
 *
 * @param authorPx the box's own max-height in pixels as the page declared it, or null for "none".
 */
export function effectiveMaxHeight(measuredPx: number, authorPx: number | null): number {
  if (authorPx === null || !Number.isFinite(authorPx) || authorPx <= 0) return measuredPx
  return Math.min(measuredPx, Math.round(authorPx))
}

/** Read a resolved CSS length such as "420px" back to a number. "none", "" and junk give null. */
export function parseMaxHeightPx(value: string | null | undefined): number | null {
  if (!value) return null
  const m = /^([0-9]*\.?[0-9]+)px$/.exec(value.trim())
  return m ? Number(m[1]) : null
}

// ── THE SWEEP ITSELF ──────────────────────────────────────────────────────────────────────────────
// The DOM walk lives here, next to the geometry, and not in the React component, for the reason this
// whole file exists: one home. `TableScrollGuard` only decides WHEN to run it (mount, resize, rows
// arriving — NOT on scroll any more: a height that does not depend on where the box sits has nothing
// to re-measure when the page moves, and re-measuring on scroll is what let the creep above happen); WHAT it does is this function, which `prove_table_scroll.mjs` drives directly and
// which the browser measurement drives against the real stylesheet. The element types are structural
// on purpose — no `lib.dom` here, so the module stays importable by a plain Node proof.

/** Where the PAGE's own ceiling is remembered. It is written to the ELEMENT, not to a map held by
 *  the component, and this is the whole reason: the moment this control writes a height of its own,
 *  `getComputedStyle` reports OUR value, so anything that reads the author's ceiling a second time
 *  reads our own answer back — and a page that deliberately asked for a 260px preview would have
 *  that 260px taken for its own, then ours, then ours again. An attribute survives a remount; a map
 *  does not (measured 2026-12-17, when a box held in a WeakMap could never grow back). */
export const TABLE_SCROLL_CAP_ATTR = 'data-table-scroll-cap'

export interface ScrollBoxElement extends BoxNode {
  getAttribute(name: string): string | null
  setAttribute(name: string, value: string): void
  readonly style: { maxHeight: string }
}
export interface ScrollBoxDocument {
  querySelectorAll(selector: string): ArrayLike<ScrollBoxElement>
}

/**
 * Mark every table's scroll box and cap it at one window, so its bottom edge — and therefore its
 * horizontal scroll bar — is never further than one page-scroll away. Idempotent: running it again
 * writes nothing unless the window changed.
 *
 * @param readComputedMaxHeight the box's resolved `max-height` as the browser reports it. Consulted
 *        ONCE per element, before this function has written a height to it, and then remembered on
 *        the element itself.
 * @returns the boxes it touched, so a caller (and a test) can see what it did.
 */
export function applyTableScrollBoxes(
  doc: ScrollBoxDocument,
  viewportPx: number,
  readComputedMaxHeight: (el: ScrollBoxElement) => string | null,
): ScrollBoxElement[] {
  const boxes: ScrollBoxElement[] = []
  const tables = doc.querySelectorAll('table')
  for (let i = 0; i < tables.length; i++) {
    const box = scrollBoxFor(tables[i]) as ScrollBoxElement | null
    if (box && !boxes.includes(box)) boxes.push(box)
  }
  for (const box of boxes) {
    // The author's ceiling first, BEFORE anything of ours could be read back as theirs.
    if (!box.hasAttribute(TABLE_SCROLL_CAP_ATTR)) {
      // `|| 'none'`, not `?? 'none'`: an empty string is what a DOM with no layout reports, and
      // storing it would leave the attribute looking unset on every later pass.
      box.setAttribute(TABLE_SCROLL_CAP_ATTR, readComputedMaxHeight(box) || 'none')
    }
    // Then the marker: the stylesheet's `overflow: auto` is what makes this element a scroll box,
    // and the height below means nothing without it.
    if (!box.hasAttribute(TABLE_SCROLL_ATTR)) box.setAttribute(TABLE_SCROLL_ATTR, '')
    const measured = scrollBoxMaxHeight(viewportPx)
    const next = `${effectiveMaxHeight(measured, parseMaxHeightPx(box.getAttribute(TABLE_SCROLL_CAP_ATTR)))}px`
    // Write only on a real change: a style write that wakes the observer that caused it is a loop.
    if (box.style.maxHeight !== next) box.style.maxHeight = next
  }
  return boxes
}
