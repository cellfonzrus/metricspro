// Unit tests for the one home of "where does a table's scroll bar sit" (index §CORE-100).
//
// Owner 2026-12-17: the horizontal bar sat at the bottom of the TABLE, so a 300-row employee table
// had to be scrolled to its end before it could be scrolled sideways. Owner 2026-12-26, on the Gross
// Profit report: the stores "appear one by one from nbottom to utop when scrolled" — the first answer
// had measured the box from its own top, leaving it 121px tall there and leaving the document too
// short to scroll, so it could never grow. The numbers below are the ones MEASURED in a real
// Chromium on that page shape (a table 663px down an 800px window), not invented ones.
import { describe, expect, it } from 'vitest'
import {
  BOTTOM_GUTTER_PX, TABLE_SCROLL_ATTR, TABLE_SCROLL_CAP_ATTR,
  applyTableScrollBoxes, effectiveMaxHeight, parseMaxHeightPx, scrollBoxFor, scrollBoxMaxHeight,
  type ScrollBoxDocument, type ScrollBoxElement,
} from './table-scroll'

/** The smallest thing the module will accept. The module takes structural types precisely so a test
 *  needs no DOM to drive it — and, since 2026-12-26, no position either. */
interface TestNode extends ScrollBoxElement {
  readonly parentElement: TestNode | null
  attrs: Record<string, string>
  style: { maxHeight: string }
}

const node = (tagName: string, parentElement: TestNode | null = null,
              attrs: Record<string, string> = {}): TestNode => ({
  tagName, parentElement, attrs, style: { maxHeight: '' },
  hasAttribute(n: string) { return n in this.attrs },
  getAttribute(n: string) { return n in this.attrs ? this.attrs[n] : null },
  setAttribute(n: string, v: string) { this.attrs[n] = v },
})
const doc = (tables: TestNode[]): ScrollBoxDocument => ({ querySelectorAll: () => tables })

describe('scrollBoxMaxHeight — one window, and no position in it', () => {
  it('gives a box the window, less the gutter', () => {
    expect(scrollBoxMaxHeight(800)).toBe(800 - BOTTOM_GUTTER_PX)
  })
  it('does not depend on where the box sits — the input it had was its own output', () => {
    // MEASURED in Chromium 1280x800 with the old position-measured height, on the shape of the
    // Gross Profit report (the table is the last element): successive passes gave 521, 507, 493,
    // 479, 465, 451 — each shortening clamped the page's scroll, which moved the box down, which
    // shortened it again — and at the threshold the box flickered 321 <-> 784 <-> 321.
    expect(scrollBoxMaxHeight.length).toBeLessThanOrEqual(2)   // (viewportPx, gutterPx?) — no top
  })
  it('is never taller than the window, so the bar is at most one page-scroll away', () => {
    expect(scrollBoxMaxHeight(800)).toBeLessThanOrEqual(800)
    expect(scrollBoxMaxHeight(80)).toBe(80 - BOTTOM_GUTTER_PX)
  })
  it('never goes negative on a window smaller than the gutter', () => {
    expect(scrollBoxMaxHeight(8)).toBe(0)
  })
})

describe('effectiveMaxHeight — this control may only ever shorten a box', () => {
  it('keeps a page\'s own shorter ceiling (a 260px preview was meant)', () => {
    expect(effectiveMaxHeight(600, 260)).toBe(260)
  })
  it('uses the measured height when the page declared none', () => {
    expect(effectiveMaxHeight(600, null)).toBe(600)
  })
  it('never stretches a box past what is visible', () => {
    expect(effectiveMaxHeight(200, 900)).toBe(200)
  })
  it('reads a resolved length back, and refuses what it cannot resolve', () => {
    expect(parseMaxHeightPx('420px')).toBe(420)
    expect(parseMaxHeightPx('none')).toBeNull()
    expect(parseMaxHeightPx('70vh')).toBeNull()
  })
})

describe('scrollBoxFor — which element becomes the box', () => {
  const body = node('BODY')
  it('takes the table\'s own parent, where every page already puts the wrapper', () => {
    const card = node('DIV', body)
    expect(scrollBoxFor(node('TABLE', card))).toBe(card)
  })
  it('leaves a table with no parent alone', () => {
    expect(scrollBoxFor(node('TABLE'))).toBeNull()
  })
  it('gives a nested table no box of its own — a <td> is not a scroll box', () => {
    const outer = node('DIV', body, { [TABLE_SCROLL_ATTR]: '' })
    const td = node('TD', node('TR', node('TBODY', node('TABLE', outer))))
    expect(scrollBoxFor(node('TABLE', td))).toBeNull()
    expect(scrollBoxFor(node('TABLE', node('DIV', td)))).toBeNull()
  })
  it('refuses a box inside a box — one box per table', () => {
    const outer = node('DIV', body, { [TABLE_SCROLL_ATTR]: '' })
    expect(scrollBoxFor(node('TABLE', node('DIV', outer)))).toBeNull()
  })
})

describe('applyTableScrollBoxes — the sweep', () => {
  it('marks the box and caps it at one window', () => {
    const box = node('DIV', node('BODY'))
    applyTableScrollBoxes(doc([node('TABLE', box)]), 800, () => 'none')
    expect(box.hasAttribute(TABLE_SCROLL_ATTR)).toBe(true)
    expect(box.style.maxHeight).toBe('784px')
  })
  it('gives a table at the bottom of a busy page the same window — the 2026-12-26 report', () => {
    // 121px here, two stores, and a document too short to scroll: that was the defect.
    const box = node('DIV', node('BODY'))
    applyTableScrollBoxes(doc([node('TABLE', box)]), 800, () => 'none')
    expect(box.style.maxHeight).toBe('784px')
  })
  it('writes nothing on a second run — a style write that wakes its own observer is a loop', () => {
    const box = node('DIV', node('BODY'))
    const table = node('TABLE', box)
    let reads = 0
    applyTableScrollBoxes(doc([table]), 800, () => { reads++; return 'none' })
    const first = box.style.maxHeight
    applyTableScrollBoxes(doc([table]), 800, () => { reads++; return 'none' })
    expect(box.style.maxHeight).toBe(first)
    expect(reads).toBe(1)
  })
  it('keeps the page\'s own ceiling on the element, not in a map a remount replaces', () => {
    // Measured 2026-12-17: held in a WeakMap that a remount replaced, the control read its own
    // written height back as the page's ceiling and a 121px box could never grow.
    const box = node('DIV', node('BODY'))
    const table = node('TABLE', box)
    const readsItsOwnAnswerBack = (el: ScrollBoxElement) => el.style.maxHeight || 'none'
    applyTableScrollBoxes(doc([table]), 800, readsItsOwnAnswerBack)
    expect(box.style.maxHeight).toBe('784px')
    applyTableScrollBoxes(doc([table]), 600, readsItsOwnAnswerBack)
    expect(box.style.maxHeight).toBe('584px')          // a smaller window, not our own last answer
    expect(box.getAttribute(TABLE_SCROLL_CAP_ATTR)).toBe('none')
  })
  it('measures a box holding two tables once', () => {
    const box = node('DIV', node('BODY'))
    expect(applyTableScrollBoxes(doc([node('TABLE', box), node('TABLE', box)]), 800, () => 'none')).toHaveLength(1)
  })
  it('writes nothing when the page has no table', () => {
    expect(applyTableScrollBoxes(doc([]), 800, () => 'none')).toHaveLength(0)
  })
})
