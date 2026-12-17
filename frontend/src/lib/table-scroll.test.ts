// Unit tests for the one home of "where does a table's scroll bar sit" (index §CORE-100).
//
// Owner 2026-12-17: the horizontal bar sat at the bottom of the TABLE, so a 300-row employee table
// had to be scrolled to its end before it could be scrolled sideways. The numbers below are the ones
// MEASURED in a real Chromium on a page shaped like this app's busiest — a table whose top is 663px
// down an 800px window — not invented ones.
import { describe, expect, it } from 'vitest'
import {
  BOTTOM_GUTTER_PX, MIN_BOX_PX, TABLE_SCROLL_ATTR, TABLE_SCROLL_CAP_ATTR,
  applyTableScrollBoxes, effectiveMaxHeight, parseMaxHeightPx, scrollBoxFor, scrollBoxMaxHeight,
  type ScrollBoxDocument, type ScrollBoxElement,
} from './table-scroll'

/** The smallest thing the module will accept, plus a `rect` the test can move up and down the
 *  window. The module takes structural types precisely so a test needs no DOM to drive it. */
interface TestNode extends ScrollBoxElement {
  readonly parentElement: TestNode | null
  attrs: Record<string, string>
  rect: { top: number }
  style: { maxHeight: string }
}

const node = (tagName: string, parentElement: TestNode | null = null,
              attrs: Record<string, string> = {}): TestNode => ({
  tagName, parentElement, attrs, style: { maxHeight: '' }, rect: { top: 0 },
  hasAttribute(n: string) { return n in this.attrs },
  getAttribute(n: string) { return n in this.attrs ? this.attrs[n] : null },
  setAttribute(n: string, v: string) { this.attrs[n] = v },
  getBoundingClientRect() { return this.rect },
})
const doc = (tables: TestNode[]): ScrollBoxDocument => ({ querySelectorAll: () => tables })

describe('scrollBoxMaxHeight — the bottom edge lands inside the window', () => {
  it('gives a table at the top of the page the whole window, less the gutter', () => {
    expect(scrollBoxMaxHeight(0, 800)).toBe(800 - BOTTOM_GUTTER_PX)
  })
  it('gives a table 663px down an 800px window only what is visible (the measured busy page)', () => {
    expect(scrollBoxMaxHeight(663, 800)).toBe(121)
    expect(663 + scrollBoxMaxHeight(663, 800)).toBeLessThanOrEqual(800)
  })
  it.each([0, 100, 300, 500, 663, 688])('keeps the bar on screen at depth %i', top => {
    expect(top + scrollBoxMaxHeight(top, 800)).toBeLessThanOrEqual(800)
  })
  it('lets a box scrolled past the top of the window fill it, rather than grow past it', () => {
    expect(scrollBoxMaxHeight(-900, 800)).toBe(scrollBoxMaxHeight(0, 800))
  })
  it('never squeezes below the floor — a scroll bar with no rows over it is worse', () => {
    expect(scrollBoxMaxHeight(799, 800)).toBe(MIN_BOX_PX)
  })
  it('keeps the floor low, because a 220px floor is what put the bar under the fold', () => {
    expect(MIN_BOX_PX).toBeLessThanOrEqual(120)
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
  it('marks the box and caps it to what is visible', () => {
    const box = node('DIV', node('BODY')); box.rect.top = 663
    applyTableScrollBoxes(doc([node('TABLE', box)]), 800, () => 'none')
    expect(box.hasAttribute(TABLE_SCROLL_ATTR)).toBe(true)
    expect(box.style.maxHeight).toBe('121px')
  })
  it('writes nothing on a second run — a style write that wakes its own observer is a loop', () => {
    const box = node('DIV', node('BODY')); box.rect.top = 300
    const table = node('TABLE', box)
    let reads = 0
    applyTableScrollBoxes(doc([table]), 800, () => { reads++; return 'none' })
    const first = box.style.maxHeight
    applyTableScrollBoxes(doc([table]), 800, () => { reads++; return 'none' })
    expect(box.style.maxHeight).toBe(first)
    expect(reads).toBe(1)
  })
  it('GROWS the box as the table rises up the window — the measured regression', () => {
    // Held in a map a remount replaced, a 121px box stayed 121px when 531px was available, because
    // the browser reports OUR height once we have written one. The ceiling lives on the element.
    const box = node('DIV', node('BODY')); box.rect.top = 663
    const table = node('TABLE', box)
    const readsItsOwnAnswerBack = (el: ScrollBoxElement) => el.style.maxHeight || 'none'
    applyTableScrollBoxes(doc([table]), 800, readsItsOwnAnswerBack)
    expect(box.style.maxHeight).toBe('121px')
    box.rect.top = 253
    applyTableScrollBoxes(doc([table]), 800, readsItsOwnAnswerBack)
    expect(box.style.maxHeight).toBe('531px')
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
