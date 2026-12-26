'use client'
// ── THE TABLE SCROLL BAR IS ON THE SCREEN — the one control, mounted once ─────────────────────────
//
// OWNER REPORT 2026-12-17: on a table wider than the window you had to scroll the PAGE to the bottom
// to reach the horizontal bar, then drag it sideways, then scroll back up. Index §CORE-100.
//
// WHY A COMPONENT AND NOT A CLASS. The box has to be MARKED (one box per table, never a <td>, never
// a box inside a box) and the page's own shorter ceiling has to be read once and remembered on the
// element before anything of ours can be read back as the page's; neither is sayable in a
// stylesheet. The height is the window's — `window.innerHeight`, not `100vh`, which on a mobile
// browser is the large viewport and taller than the window with its chrome showing.
//
// IT NO LONGER MEASURES THE TABLE'S POSITION (owner report 2026-12-26, §CORE-100.7). It did, and on
// the Gross Profit report — where the table is the last element — that left the box 121px tall and
// the document too short to scroll, so the stores could only be dragged past a two-row window one at
// a time. A height measured from a position the height itself moves has no fixed point: see
// src/lib/table-scroll.ts for the measured creep and flicker.
//
// WHY MOUNTED IN THE ROOT LAYOUT. 624 tables live in 290 files across every module tree. Asking each
// to opt in is what produced today's 93-of-624 (CLAUDE.md 2026-09-20: a fact every caller needs lives
// in ONE home and the callers dereference it — they do not each keep a copy). This renders nothing
// and sits beside UnsafeLinkGuard, the same app-wide-net pattern, so it covers the platform shell,
// /portal, /employee, /onboard and the operator screens with one mount. Every tenant, by
// construction: there is no org in it to get wrong.
//
// WHAT IT DOES NOT DO. It never changes a table, only the box around it; it only ever sets a
// `max-height`, which binds solely when the content is TALLER than the room available, so a short
// table renders exactly as it did before — no scroll bar, no sticky header, nothing to notice.
import { useEffect } from 'react'
import { applyTableScrollBoxes, type ScrollBoxElement } from '@/lib/table-scroll'

export default function TableScrollGuard() {
  useEffect(() => {
    let frame = 0

    const measure = () => {
      frame = 0
      applyTableScrollBoxes(
        document as unknown as Parameters<typeof applyTableScrollBoxes>[0],
        window.innerHeight,
        (el: ScrollBoxElement) => getComputedStyle(el as unknown as Element).maxHeight,
      )
    }

    const schedule = () => { if (!frame) frame = requestAnimationFrame(measure) }

    measure()
    window.addEventListener('resize', schedule)
    // NO scroll listener. The height depends on the window alone, so a page that has moved has
    // nothing to re-measure — and re-measuring on scroll is precisely what let a shrinking box clamp
    // the page's scroll, move its own top and shrink again (the measured creep, §CORE-100.7).
    // childList/subtree ONLY — deliberately not `attributes`, which would observe this very control's
    // own writes. Rows arriving from a fetch, a filter re-render and a route change all land here.
    const mo = new MutationObserver(schedule)
    mo.observe(document.body, { childList: true, subtree: true })

    return () => {
      if (frame) cancelAnimationFrame(frame)
      window.removeEventListener('resize', schedule)
      mo.disconnect()
    }
  }, [])
  return null
}
