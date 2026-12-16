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
import { consoleScreenRefused } from '@/lib/operator'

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

// ── §CORE-95, the gap this change's own security review found ────────────────────────────────
// Moving the eleven screens into `(operator)` took them out of `platformPathOK`'s reach, which had
// bounced a NARROW-ROLE operator (support / readonly / billing) who typed one of their addresses.
// The data was never reachable — every endpoint still gates — but an operator could sit looking at
// a frame of refusals. The server now says which of the console's own screens a caller's
// capabilities do not open, and this pure function is the one place that answer is applied.
describe('a console screen the operator s role does not open', () => {
  it('refuses the withheld screen and nothing else', () => {
    const withheld = ['/admin/tenants', '/admin/pricing']
    expect(consoleScreenRefused('/admin/tenants', withheld)).toBe(true)
    expect(consoleScreenRefused('/admin/tenants/42', withheld)).toBe(true)
    expect(consoleScreenRefused('/admin/pricing', withheld)).toBe(true)
    expect(consoleScreenRefused('/admin/billing', withheld)).toBe(false)
    expect(consoleScreenRefused('/operator', withheld)).toBe(false)
  })

  it('never refuses a path that merely starts with the same letters', () => {
    // `/admin/tenants` must not withhold `/admin/tenant-gates`, which is a different screen with a
    // different capability. A prefix test on raw strings gets this wrong.
    expect(consoleScreenRefused('/admin/tenant-gates', ['/admin/tenants'])).toBe(false)
    expect(consoleScreenRefused('/admin/billing-usage', ['/admin/billing'])).toBe(false)
  })

  it('refuses nothing when the server withheld nothing', () => {
    // The owner holds every capability, so this is the ordinary case and it must cost nothing.
    for (const p of ['/operator', '/admin/tenants', '/admin/control-box', '/anything'])
      expect(consoleScreenRefused(p, [])).toBe(false)
  })

  it('is total — a missing or malformed list refuses nothing, never everything', () => {
    // FAIL-OPEN IS CORRECT HERE AND ONLY HERE: this function hides an affordance, it does not
    // protect data. A browser that could not read the list must not lock an operator out of a
    // console their endpoints would answer. The refusal that matters is the API's.
    expect(consoleScreenRefused('/admin/tenants', undefined as unknown as string[])).toBe(false)
    expect(consoleScreenRefused('/admin/tenants', null as unknown as string[])).toBe(false)
    expect(consoleScreenRefused('', ['/admin/tenants'])).toBe(false)
    expect(consoleScreenRefused('/admin/tenants', ['' as string])).toBe(false)
  })
})
