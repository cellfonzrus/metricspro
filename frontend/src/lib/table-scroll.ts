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
// Pure geometry + pure element selection, no React and no DOM types, so `prove_table_scroll.mjs`
// drives this module exactly as it ships (see ts_import.mjs for why there is no second copy).

/** The attribute the one control marks a scroll box with. The stylesheet keys off it, so a box
 *  cannot be styled without having been measured, and cannot be measured without being styled. */
export const TABLE_SCROLL_ATTR = 'data-table-scroll'

/** Breathing room under the box so the scroll bar is not flush against the window edge. */
export const BOTTOM_GUTTER_PX = 16

/** The floor, and it is deliberately LOW — a sticky header, two rows and the bar itself.
 *
 *  MEASURED 2026-12-17 in a real Chromium, on a page shaped like this app's busiest (title, filter
 *  bar, four stat tiles, a chart, then the table): the table's top is 663px down an 800px window, so
 *  only 121px of it is visible before you scroll. A floor of 220px there would put the box's bottom
 *  edge — the horizontal bar — 85px BELOW the fold, which is the complaint again, smaller. So the
 *  floor gives way to the window: at the top of such a page you get a short box whose bar you can
 *  reach, and the box GROWS as you scroll, because the measurement runs on scroll too. At 420px down
 *  that same page the box is a full 568px with the bar on screen throughout. A box is never squeezed
 *  below this, because a scroll bar with no rows above it would be worse than either. */
export const MIN_BOX_PX = 96

/** Elements that are part of a table's own skeleton. A table inside one of these is a NESTED table;
 *  its scroll box is the outer table's box, never a `<td>`. */
const TABLE_PARTS = ['TABLE', 'THEAD', 'TBODY', 'TFOOT', 'TR', 'TD', 'TH', 'CAPTION', 'COLGROUP']

/**
 * How tall the scroll box may be so that its BOTTOM EDGE — where the horizontal scroll bar is drawn —
 * lands inside the window.
 *
 * @param topPx      the box's top, in window coordinates (what getBoundingClientRect().top gives:
 *                   negative once the page is scrolled past it).
 * @param viewportPx the window's inner height.
 */
export function scrollBoxMaxHeight(
  topPx: number,
  viewportPx: number,
  gutterPx: number = BOTTOM_GUTTER_PX,
  minPx: number = MIN_BOX_PX,
): number {
  // A box scrolled partly off the TOP of the window may fill everything below the window's top edge.
  const top = Math.max(0, topPx)
  const cap = Math.max(0, viewportPx - gutterPx)          // never taller than the window itself
  const room = viewportPx - top - gutterPx                // what is actually visible below the top
  const floor = Math.min(minPx, cap)                      // the minimum, unless the window is smaller
  return Math.round(Math.max(floor, Math.min(room, cap)))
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
// whole file exists: one home. `TableScrollGuard` only decides WHEN to run it (mount, resize, scroll,
// rows arriving); WHAT it does is this function, which `prove_table_scroll.mjs` drives directly and
// which the browser measurement drives against the real stylesheet. The element types are structural
// on purpose — no `lib.dom` here, so the module stays importable by a plain Node proof.

/** Where the PAGE's own ceiling is remembered. It is written to the ELEMENT, not to a map held by
 *  the component, and this is the whole reason: the moment this control writes a height of its own,
 *  `getComputedStyle` reports OUR value, so anything that reads the author's ceiling a second time
 *  reads our own answer back and the box can never grow again. Measured: with the memory held in a
 *  map that a remount replaced, a box capped at 121px stayed 121px after scrolling, when 568px was
 *  available. An attribute survives the remount; a map does not. */
export const TABLE_SCROLL_CAP_ATTR = 'data-table-scroll-cap'

export interface ScrollBoxElement extends BoxNode {
  getAttribute(name: string): string | null
  setAttribute(name: string, value: string): void
  getBoundingClientRect(): { top: number }
  readonly style: { maxHeight: string }
}
export interface ScrollBoxDocument {
  querySelectorAll(selector: string): ArrayLike<ScrollBoxElement>
}

/**
 * Mark every table's scroll box and cap it so its bottom edge — and therefore its horizontal scroll
 * bar — lands inside the window. Idempotent: running it again writes nothing unless something moved.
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
    const measured = scrollBoxMaxHeight(box.getBoundingClientRect().top, viewportPx)
    const next = `${effectiveMaxHeight(measured, parseMaxHeightPx(box.getAttribute(TABLE_SCROLL_CAP_ATTR)))}px`
    // Write only on a real change: a style write that wakes the observer that caused it is a loop.
    if (box.style.maxHeight !== next) box.style.maxHeight = next
  }
  return boxes
}
