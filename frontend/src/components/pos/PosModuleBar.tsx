'use client'
// ── THE POS MODULES, ACROSS THE TOP OF EVERY POS PAGE (§POS-24, owner ask 2026-12-19) ────────────
//
// Owner, verbatim: *"all the other modules should be shown on top spread from left t right so the
// employees dont have to go out of the reqguter to use the customer screen or product scrteen"*.
//
// THE CLASS, not the instance. Every POS page is `tileOnly`, so none of them is in the sidebar: the
// ONLY way between two POS screens was out to the group's hub dashboard and back in. That is not a
// POS problem — it is what `tileOnly` means — but POS is where somebody stands at a counter with a
// customer waiting, so POS is where it had to be fixed first. The bar is mounted ONCE, in
// `(platform)/pos/layout.tsx`, which runs for every `/pos/*` route and nothing else; the alternative
// is twenty pages and twenty chances to forget page twenty-one.
//
// ★ IT REVEALS NOTHING. The entries are `useHubGate().gateItems` over the group's OWN declared NAV
// items — THE one home for "may this viewer open this page from a tile" (§CORE-33.2 / the 2026-10-14
// hub-gate work). A second predicate written here is exactly the defect that put eleven pages a
// store rep could not open onto the Workforce dashboard, so there is no predicate here at all: this
// file decides what the bar LOOKS like and asks the gate what goes in it. Locked — the lock fails the
// build if this component stops dereferencing `useHubGate`.
//
// ★ NO LOCKOUT ★. A viewer the gate admits to nothing gets no bar rather than an empty strip, and
// the page below renders unchanged. The bar never hides the page it sits on.
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useMemo } from 'react'
import { useHubGate } from '@/lib/hub-gate'
import { NAV, navPath, type NavItem } from '@/lib/rbac'
import { frontDoorFirst, groupHubItem } from '@/lib/tile-hubs'

/** The group this bar is for. Named once, read from NAV — never a hand-written item list. */
export const POS_GROUP = 'Point of Sale'

const same = (a: string, b: string) => navPath(a) === navPath(b)

export default function PosModuleBar() {
  const pathname = usePathname() || ''
  const { gateItems, canOpen, groupOK } = useHubGate()

  const group = useMemo(() => NAV.find(g => g.group === POS_GROUP), [])
  // `gateItems` drops '/hub/…' rows (a dashboard must not tile a link to itself); on a WORKING page
  // the dashboard is a legitimate destination, so it is asked for separately and placed last.
  // ORDER IS THE ASK: *"spread from left t right"*. The group's declared order drives the sidebar and
  // the hub, where the setup wizard deliberately comes first; on the BAR the thing you work in comes
  // first, so the front door is lifted to the front and everything else keeps its declared order.
  // Lifting it here rather than reordering NAV leaves every other surface byte-identical.
  const items: NavItem[] = useMemo(() => {
    if (!group || !groupOK(group)) return []
    return frontDoorFirst(gateItems(group.items), group.frontDoor)
  }, [group, groupOK, gateItems])
  const hub = group ? groupHubItem(group.items) : undefined
  const hubHref = hub && canOpen(hub.href) ? hub.href : null

  if (!items.length) return null

  return (
    <nav aria-label="Point of Sale" style={{
      display: 'flex', alignItems: 'center', gap: 4, padding: '7px 16px',
      background: 'var(--surface)', borderBottom: '1px solid var(--border)',
      overflowX: 'auto', whiteSpace: 'nowrap', scrollbarWidth: 'thin',
    }}>
      {items.map(it => {
        const current = same(it.href, pathname)
        return (
          <Link key={it.href} href={it.href}
            aria-current={current ? 'page' : undefined}
            style={{
              display: 'inline-flex', alignItems: 'center', gap: 6,
              padding: '6px 11px', borderRadius: 'var(--radius-sm)', fontSize: 13,
              fontWeight: current ? 700 : 500, textDecoration: 'none',
              color: current ? 'var(--text)' : 'var(--text2)',
              background: current ? 'var(--surface2)' : 'transparent',
              border: `1px solid ${current ? 'var(--border2)' : 'transparent'}`,
            }}>
            <span aria-hidden>{it.icon}</span>{it.label}
          </Link>
        )
      })}
      {hubHref && (
        <Link href={hubHref} style={{
          marginLeft: 'auto', paddingLeft: 12, fontSize: 12.5, fontWeight: 600,
          color: 'var(--text3)', textDecoration: 'none', whiteSpace: 'nowrap',
        }}>All POS tools →</Link>
      )}
    </nav>
  )
}
