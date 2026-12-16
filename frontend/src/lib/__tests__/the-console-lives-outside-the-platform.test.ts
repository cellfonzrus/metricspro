// OWNER DIRECTIVE 2026-12-16: *"console should liv e out side teh main platform"*.
//
// §38 marked a screen `platformOnly` and then asked WHO IS LOOKING — `platformOK(entry, user)` — so
// the platform operator's own screens were hidden from every tenant admin and still rendered INSIDE
// the company application, with its sidebar, its company switcher and its branding, for the one
// person who holds platform authority. That is the half of "rather than a part of main functioning
// platform" that §CORE-93 did not do.
//
// ★ THE CLASS ★ Which surface a screen belongs to is a fact about THE SCREEN, not about who is
// looking. A question that takes a user can be answered two ways for two people, which is exactly
// how one person kept being served the platform's own tools inside a company's application.
import { describe, it, expect } from 'vitest'
import * as rbac from '@/lib/rbac'
import { NAV, TENANT_NAV, PLATFORM_ONLY_HREFS, navOffered } from '@/lib/rbac'

describe('which surface offers a screen is a fact about the screen', () => {
  it('takes no user, so it cannot answer two ways', () => {
    expect(navOffered.length).toBe(2)
    expect(String(navOffered)).not.toMatch(/super_admin|isPlatformAdmin/)
  })

  it('the company application offers exactly the screens that are not platform-only', () => {
    for (const g of NAV) {
      for (const it of g.items) {
        const po = !!(g.platformOnly || it.platformOnly)
        expect(navOffered({ platformOnly: po }, 'tenant')).toBe(!po)
        expect(navOffered({ platformOnly: po }, 'console')).toBe(po)
      }
    }
  })

  it('the two surfaces partition every entry — nothing is on both, nothing on neither', () => {
    for (const po of [true, false, undefined]) {
      const t = navOffered({ platformOnly: po }, 'tenant')
      const c = navOffered({ platformOnly: po }, 'console')
      expect(t).not.toBe(c)
    }
  })
})

describe('★ NO LOCKOUT ★', () => {
  it('every platform-only screen is offered on the console surface', () => {
    expect(PLATFORM_ONLY_HREFS.size).toBeGreaterThan(0)
    for (const h of PLATFORM_ONLY_HREFS) {
      const entries = NAV.flatMap(g => g.items.map(it => ({ g, it }))).filter(x => x.it.href === h)
      expect(entries.length).toBeGreaterThan(0)
      for (const { g, it } of entries) {
        expect(navOffered({ platformOnly: !!(g.platformOnly || it.platformOnly) }, 'console')).toBe(true)
      }
    }
  })
})

describe('the tenant NAV and the tenant surface cannot disagree', () => {
  it('TENANT_NAV holds no screen the tenant surface refuses', () => {
    for (const g of TENANT_NAV) {
      for (const it of g.items) {
        expect(navOffered({ platformOnly: !!(g.platformOnly || it.platformOnly) }, 'tenant')).toBe(true)
        expect(PLATFORM_ONLY_HREFS.has(it.href)).toBe(false)
      }
    }
  })

  it('platformOK is gone — the company surface no longer asks who is looking', () => {
    expect((rbac as Record<string, unknown>).platformOK).toBeUndefined()
  })
})
