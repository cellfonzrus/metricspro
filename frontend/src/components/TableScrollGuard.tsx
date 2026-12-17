'use client'
// ── THE TABLE SCROLL BAR IS ON THE SCREEN — the one control, mounted once ─────────────────────────
//
// OWNER REPORT 2026-12-17: on a table wider than the window you had to scroll the PAGE to the bottom
// to reach the horizontal bar, then drag it sideways, then scroll back up. Index §CORE-100.
//
// WHY A COMPONENT AND NOT A CLASS. A stylesheet can say "cap this box at 70% of the window"; it
// cannot say "cap this box so its BOTTOM lands inside the window", because that depends on how far
// down the page the table starts, which differs per page and changes as the window resizes, as
// filters open and as rows load. Every previous attempt wrote a constant instead — `100vh - 220px`,
// `70vh` — and each is wrong on exactly the busy pages the complaint comes from. This measures.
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
    // Passive: the page's own scrolling must never wait on this. As the table's top rises towards the
    // window's top edge the box is allowed to grow, so the bar stays at the bottom of what you see.
    window.addEventListener('scroll', schedule, { passive: true })
    // childList/subtree ONLY — deliberately not `attributes`, which would observe this very control's
    // own writes. Rows arriving from a fetch, a filter re-render and a route change all land here.
    const mo = new MutationObserver(schedule)
    mo.observe(document.body, { childList: true, subtree: true })

    return () => {
      if (frame) cancelAnimationFrame(frame)
      window.removeEventListener('resize', schedule)
      window.removeEventListener('scroll', schedule)
      mo.disconnect()
    }
  }, [])
  return null
}
