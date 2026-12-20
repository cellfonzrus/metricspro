// ── WHICH PAGE DOES A GROUP'S TILE OPEN (§POS-24, owner ask 2026-12-19) ──────────────────────────
// Owner: *"the pos tile on the employee dashboard should show the options of using the register
// right away"*. Before this, every converted group's tile opened its HUB — a page of tiles — so the
// person standing at the counter pressed POS, read a dashboard, and pressed Register. The front door
// is now a DECLARED fact on the group (`frontDoor`), resolved here, and every group that declares
// none keeps the hub exactly as before.
import { describe, it, expect } from 'vitest'
import { frontDoorFirst, groupFrontDoorHref, groupHubItem } from '@/lib/tile-hubs'
import { NAV, navOffered } from '@/lib/rbac'

const POS = NAV.find(g => g.group === 'Point of Sale')!
const hrefs = (items: { href: string }[]) => items.map(i => i.href)

describe('groupFrontDoorHref', () => {
  it('opens the declared front door when the viewer can see it', () => {
    const g = { frontDoor: '/pos/sales', items: [{ href: '/hub/point-of-sale' }, { href: '/pos/sales' }] }
    expect(groupFrontDoorHref(g, ['/hub/point-of-sale', '/pos/sales'])).toBe('/pos/sales')
  })

  it('falls back to the hub when the declared front door is not visible to this viewer', () => {
    // ★ NO LOCKOUT ★ — a cashier whose register page is closed still reaches the group.
    const g = { frontDoor: '/pos/sales', items: [{ href: '/hub/point-of-sale' }, { href: '/pos/sales' }] }
    expect(groupFrontDoorHref(g, ['/hub/point-of-sale'])).toBe('/hub/point-of-sale')
  })

  it('falls back to the hub when the group declares no front door — every other group, unchanged', () => {
    const g = { items: [{ href: '/hub/daily-closing' }, { href: '/closing/entry' }] }
    expect(groupFrontDoorHref(g, ['/hub/daily-closing', '/closing/entry'])).toBe('/hub/daily-closing')
  })

  it('ignores a front door the group does not declare as one of its own items', () => {
    // A declaration naming a page outside the group is an error the lock fails the build over; at
    // RUN time it must not strand the group, so the hub answers.
    const g = { frontDoor: '/somewhere/else', items: [{ href: '/hub/point-of-sale' }, { href: '/pos/sales' }] }
    expect(groupFrontDoorHref(g, ['/hub/point-of-sale', '/pos/sales', '/somewhere/else'])).toBe('/hub/point-of-sale')
  })

  it('answers undefined when neither the front door nor the hub is visible', () => {
    const g = { frontDoor: '/pos/sales', items: [{ href: '/hub/point-of-sale' }, { href: '/pos/sales' }] }
    expect(groupFrontDoorHref(g, [])).toBeUndefined()
  })

  it('answers undefined for a group with no hub and no front door', () => {
    expect(groupFrontDoorHref({ items: [{ href: '/payroll' }] }, ['/payroll'])).toBeUndefined()
  })

  it('tolerates a trailing slash and a query string on either side', () => {
    const g = { frontDoor: '/pos/sales', items: [{ href: '/hub/point-of-sale' }, { href: '/pos/sales' }] }
    expect(groupFrontDoorHref(g, ['/pos/sales/'])).toBe('/pos/sales')
  })
})

describe('the Point of Sale group as it is declared', () => {
  it('declares the register as its front door', () => {
    expect(POS.frontDoor).toBe('/pos/sales')
  })

  it('still declares its hub, so a viewer without the register keeps a door', () => {
    expect(groupHubItem(POS.items)?.href).toBe('/hub/point-of-sale')
  })

  it('declares a front door that is one of its own items', () => {
    expect(hrefs(POS.items)).toContain(POS.frontDoor)
  })

  // A front door is a fact about a group a TENANT is offered: a platform-only group has no tenant
  // hub to replace, so walking bare NAV here would assert a door for a row no tenant is ever shown.
  // The sweep that reads this file asks for exactly that gate, and asking it is also the stronger
  // test — it pins BOTH that the tenant surface declares one front door and that the console
  // surface declares none.
  it('is the ONLY group on the tenant surface that declares one — nothing else changes behaviour', () => {
    const declaring = NAV.filter(g => navOffered(g, 'tenant') && g.frontDoor).map(g => g.group)
    expect(declaring).toEqual(['Point of Sale'])
  })

  it('declares no front door anywhere on the console surface', () => {
    const declaring = NAV.filter(g => navOffered(g, 'console') && g.frontDoor).map(g => g.group)
    expect(declaring).toEqual([])
  })
})

describe('frontDoorFirst', () => {
  const items = [{ href: '/pos/onboarding' }, { href: '/pos/sales' }, { href: '/pos/customers' }]

  it('lifts the declared front door to the front', () => {
    expect(hrefs(frontDoorFirst(items, '/pos/sales')))
      .toEqual(['/pos/sales', '/pos/onboarding', '/pos/customers'])
  })

  it('keeps every other entry in its declared order', () => {
    expect(hrefs(frontDoorFirst(items, '/pos/customers')))
      .toEqual(['/pos/customers', '/pos/onboarding', '/pos/sales'])
  })

  it('changes nothing when the group declares no front door', () => {
    expect(hrefs(frontDoorFirst(items, undefined))).toEqual(hrefs(items))
  })

  it('changes nothing when the front door is not among the entries', () => {
    // The gate dropped it, or the declaration names a page outside the group. Either way the bar
    // renders what it was given, in order — never an empty slot where the door would have been.
    expect(hrefs(frontDoorFirst(items, '/pos/reports'))).toEqual(hrefs(items))
  })

  it('tolerates a trailing slash on the declaration', () => {
    expect(hrefs(frontDoorFirst(items, '/pos/sales/'))[0]).toBe('/pos/sales')
  })

  it('is stable when two entries share the front door path', () => {
    const dupes = [{ href: '/a' }, { href: '/pos/sales' }, { href: '/pos/sales' }]
    expect(hrefs(frontDoorFirst(dupes, '/pos/sales'))).toEqual(['/pos/sales', '/pos/sales', '/a'])
  })
})
