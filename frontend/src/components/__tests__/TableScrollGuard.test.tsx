// The integration test for the app-wide table scroll box (index §CORE-100): the REAL component, in a
// REAL DOM, over pages shaped like this app's — one that uses the old `table-wrapper` class, one that
// has never heard of it, and one whose rows arrive after the first paint.
//
// Since the 2026-12-26 correction (§CORE-100.7) the height is the WINDOW's and no position is read,
// so jsdom laying nothing out no longer matters: what is under test is the wiring — that the control
// finds every table, marks its box, caps it at the window, remembers the page's own ceiling, and
// re-measures when rows arrive and when the window resizes — not the browser's layout engine.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, act } from '@testing-library/react'
import TableScrollGuard from '../TableScrollGuard'
import { TABLE_SCROLL_ATTR, TABLE_SCROLL_CAP_ATTR } from '@/lib/table-scroll'

const VIEWPORT = 800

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
    render(<TableScrollGuard />)
    await settle()
    expect(box.hasAttribute(TABLE_SCROLL_ATTR)).toBe(true)
    expect(box.style.maxHeight).toBe('784px')   // one window, less the gutter
  })

  it('treats a page that names the old class exactly the same way', async () => {
    const box = page('table-wrapper')
    render(<TableScrollGuard />)
    await settle()
    expect(box.style.maxHeight).toBe('784px')
  })

  it('caps a table at the bottom of a busy page at the window too — the 2026-12-26 report', async () => {
    // It used to read this box's own top (663px down an 800px window) and give it the 121px left
    // under it: two stores, and a document too short for the page to scroll the box back open.
    const box = page()
    render(<TableScrollGuard />)
    await settle()
    expect(box.style.maxHeight).toBe('784px')
    expect(Number(box.style.maxHeight.replace('px', ''))).toBeGreaterThan(121)
  })

  it('re-measures when rows arrive after the first paint, and when the window resizes', async () => {
    const box = page()
    render(<TableScrollGuard />)
    await settle()
    expect(box.style.maxHeight).toBe('784px')
    await act(async () => {
      box.querySelector('tbody')!.appendChild(document.createElement('tr'))
      await new Promise(r => setTimeout(r, 30))
    })
    expect(box.style.maxHeight).toBe('784px')
    Object.defineProperty(window, 'innerHeight', { value: 600, configurable: true })
    await act(async () => {
      window.dispatchEvent(new Event('resize'))
      await new Promise(r => setTimeout(r, 30))
    })
    expect(box.style.maxHeight).toBe('584px')   // the ceiling read is the page's, never our own
    expect(box.getAttribute(TABLE_SCROLL_CAP_ATTR)).toBe('none')
  })

  it('leaves a nested table to the box its outer table already has', async () => {
    const host = document.createElement('div')
    host.innerHTML = `<div id="outer"><table><tbody><tr><td id="cell">
      <table id="inner"><tbody><tr><td>x</td></tr></tbody></table></td></tr></tbody></table></div>`
    document.body.appendChild(host)
    const outer = host.querySelector('#outer') as HTMLElement
    const cell = host.querySelector('#cell') as HTMLElement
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
