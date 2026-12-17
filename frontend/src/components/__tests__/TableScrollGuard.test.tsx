// The integration test for the app-wide table scroll box (index §CORE-100): the REAL component, in a
// REAL DOM, over pages shaped like this app's — one that uses the old `table-wrapper` class, one that
// has never heard of it, and one whose rows arrive after the first paint.
//
// jsdom lays nothing out, so `getBoundingClientRect` is stubbed with the geometry MEASURED in a real
// Chromium on 2026-12-17: a table 663px down an 800px window. What is under test is the wiring —
// that the control finds every table, marks its box, caps it, remembers the page's own ceiling, and
// re-measures when rows arrive — not the browser's layout engine.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, act } from '@testing-library/react'
import TableScrollGuard from '../TableScrollGuard'
import { TABLE_SCROLL_ATTR, TABLE_SCROLL_CAP_ATTR } from '@/lib/table-scroll'

const VIEWPORT = 800

function placeAt(el: Element, top: number) {
  vi.spyOn(el, 'getBoundingClientRect').mockReturnValue({ top } as DOMRect)
}
/** Let the control's requestAnimationFrame and the MutationObserver callback run. */
async function settle() {
  await act(async () => { await new Promise(r => setTimeout(r, 30)) })
}

beforeEach(() => {
  Object.defineProperty(window, 'innerHeight', { value: VIEWPORT, configurable: true })
})
afterEach(() => { vi.restoreAllMocks(); document.body.innerHTML = '' })

function page(wrapperClass = '') {
  const host = document.createElement('div')
  host.innerHTML = `<div id="box" class="${wrapperClass}">
    <table id="t"><thead><tr><th>Employee</th></tr></thead>
    <tbody><tr><td>row</td></tr></tbody></table></div>`
  document.body.appendChild(host)
  return host.querySelector('#box') as HTMLElement
}

describe('<TableScrollGuard />', () => {
  it('caps a table that no page ever opted in — the 531-of-624 case', async () => {
    const box = page()
    placeAt(box, 663)
    render(<TableScrollGuard />)
    await settle()
    expect(box.hasAttribute(TABLE_SCROLL_ATTR)).toBe(true)
    expect(box.style.maxHeight).toBe('121px')   // 800 − 663 − 16: the bar is inside the window
  })

  it('treats a page that names the old class exactly the same way', async () => {
    const box = page('table-wrapper')
    placeAt(box, 663)
    render(<TableScrollGuard />)
    await settle()
    expect(box.style.maxHeight).toBe('121px')
  })

  it('re-measures when rows arrive after the first paint', async () => {
    const box = page()
    placeAt(box, 663)
    render(<TableScrollGuard />)
    await settle()
    expect(box.style.maxHeight).toBe('121px')
    // The filters moved the table up the page, and 200 rows landed.
    placeAt(box, 253)
    await act(async () => {
      box.querySelector('tbody')!.appendChild(document.createElement('tr'))
      await new Promise(r => setTimeout(r, 30))
    })
    expect(box.style.maxHeight).toBe('531px')   // it GREW: the ceiling read is the page's, not ours
    expect(box.getAttribute(TABLE_SCROLL_CAP_ATTR)).toBe('none')
  })

  it('leaves a nested table to the box its outer table already has', async () => {
    const host = document.createElement('div')
    host.innerHTML = `<div id="outer"><table><tbody><tr><td id="cell">
      <table id="inner"><tbody><tr><td>x</td></tr></tbody></table></td></tr></tbody></table></div>`
    document.body.appendChild(host)
    const outer = host.querySelector('#outer') as HTMLElement
    const cell = host.querySelector('#cell') as HTMLElement
    placeAt(outer, 300)
    render(<TableScrollGuard />)
    await settle()
    expect(outer.hasAttribute(TABLE_SCROLL_ATTR)).toBe(true)
    expect(cell.hasAttribute(TABLE_SCROLL_ATTR)).toBe(false)
  })

  it('renders nothing of its own', async () => {
    const { container } = render(<TableScrollGuard />)
    await settle()
    expect(container.innerHTML).toBe('')
  })
})
