// WHO IS OFFERED THE WEEKLY PERFORMANCE REVIEW — the frontend half of §COMMCALC-76.3.
//
// Owner 2026-11-16: *"allow access only for the admins"*. Owner 2026-11-30: *"Weekly Performance
// Review needs access by regional manager in cellfonzrus"*. Both hold, and the second is the reason
// this file exists: the tile used to be gated on `module: 'admin'`, so a manager the server now
// admits would have had no door to the page it serves them. A mirror that disagrees with the server
// is worse than no mirror — in one direction it hides a page somebody may open, in the other it
// offers one they will be refused.
//
// The AUTHORITY is `commcalc/weekly_review.review_access` and the bound on what a covered manager
// sees is the server's assignment read; neither is decided here. This pins the OFFER, and that the
// sidebar asks this one mirror rather than a module tick of its own.
import { describe, it, expect } from 'vitest'
import { canOpenWeeklyReview, canSeeItem, navBlockReason, REVIEW_GATED, TENANT_NAV } from '@/lib/rbac'
import type { Permissions } from '@/lib/rbac'

// `Scope` is narrower than the scopes real role rows carry ('region' / 'regional' are live words the
// backend's MARKET_OR_WIDER_SCOPES has always accepted), so a role row is built here as the stored
// JSONB it is rather than pretended into the narrower union.
const perms = (p: Record<string, unknown>) => p as unknown as Permissions

const PAGE = '/commcalc/weekly-review'
// TENANT_NAV, not bare NAV: the review is a TENANT tile, and reading the gated declaration is what
// every other consumer of the nav does (§38 locks exactly that, and a test is no exception).
const item = () => {
  for (const g of TENANT_NAV) for (const it of g.items) if (it.href === PAGE) return it
  throw new Error('the Weekly Performance Review has no nav entry')
}

describe('canOpenWeeklyReview mirrors the server\'s two tiers', () => {
  it('offers it to an administrator', () => {
    expect(canOpenWeeklyReview(perms({ scope: 'all', modules: { admin: true } }))).toBe(true)
  })

  it('offers it to a manager at market level or wider', () => {
    for (const scope of ['market', 'region', 'regional', 'all']) {
      expect(canOpenWeeklyReview(perms({ scope, modules: { commissions: true } }))).toBe(true)
    }
  })

  it('refuses a store- or self-scoped login', () => {
    expect(canOpenWeeklyReview(perms({ scope: 'store', modules: { commissions: true } }))).toBe(false)
    expect(canOpenWeeklyReview(perms({ scope: 'self' }))).toBe(false)
  })

  it('refuses a role with NO scope recorded — this surface is deliberately narrow', () => {
    expect(canOpenWeeklyReview(perms({ modules: { commissions: true } }))).toBe(false)
  })

  it('honours an explicit per-role grant either way, and never locks a super-admin out', () => {
    expect(canOpenWeeklyReview(perms({ scope: 'store', pages: { [PAGE]: true } }))).toBe(true)
    expect(canOpenWeeklyReview(perms({ scope: 'region', pages: { [PAGE]: false } }))).toBe(false)
    expect(canOpenWeeklyReview(perms({ modules: { admin: true }, pages: { [PAGE]: false } }))).toBe(true)
  })
})

describe('the sidebar asks that one mirror, not a module tick of its own', () => {
  it('has the page in REVIEW_GATED', () => {
    expect(REVIEW_GATED.has(PAGE)).toBe(true)
  })

  it('shows the tile to exactly the logins the mirror admits', () => {
    const regional = perms({ scope: 'region', modules: { commissions: true } })
    const rep = perms({ scope: 'self', modules: {} })
    expect(canSeeItem(regional, item())).toBe(true)
    expect(canSeeItem(rep, item())).toBe(false)
    expect(canSeeItem(regional, item())).toBe(canOpenWeeklyReview(regional))
    expect(canSeeItem(rep, item())).toBe(canOpenWeeklyReview(rep))
  })

  it('explains the refusal in the Roles UI rather than leaving it to be guessed', () => {
    const why = navBlockReason(perms({ scope: 'self', modules: {} }), item())
    expect(why).not.toBeNull()
    expect(String(why?.detail)).toMatch(/market/i)
    expect(navBlockReason(perms({ scope: 'market', modules: {} }), item())).toBeNull()
  })
})

describe('the limits of a mirror that is handed only `perms`', () => {
  // Security pass 2026-11-30, F5. The server answers the PLATFORM super-admin flag before any
  // stored permission, so nothing on /admin/roles can lock the platform's administrator out. This
  // mirror reads `perms.modules.admin`, a per-tenant grant, and never sees `user.super_admin` —
  // `canSeeItem` is not given the user. So the tile can be hidden from a platform super-admin whose
  // acting role is narrow. This test exists so that gap is a recorded fact rather than a surprise,
  // and so that widening the mirror later makes it fail loudly instead of silently.
  it('cannot see the platform super-admin flag, so the TILE may hide from one', () => {
    const narrowPlatformAdmin = perms({ scope: 'store', modules: {}, super_admin: true })
    expect(canOpenWeeklyReview(narrowPlatformAdmin)).toBe(false)
  })

  it('...and that is cosmetic only: the refusal names a way in, and the server decides the page', () => {
    const why = navBlockReason(perms({ scope: 'store', modules: {} }), item())
    expect(String(why?.detail)).toMatch(/tick this function/i)
  })

  it('a per-tenant admin module is still the admin tier, as the server reads it', () => {
    expect(canOpenWeeklyReview(perms({ scope: 'store', modules: { admin: true } }))).toBe(true)
  })
})

// ── THE SAME GATE NOW SERVES TWO PAGES (owner ask 2026-12-07, §COMMCALC-101) ───────────────────────
//
// The Month Review is the same kind of pack — per-store money for management — and the server
// guards it with the same `_require_weekly_review`, so the href joined REVIEW_GATED rather than
// a second mirror being invented. What that move nearly broke, and what these pin: a per-role
// override is a fact about a PAGE. While this mirror read `perms.pages['/commcalc/weekly-review']`
// by name, every grant and deny of `/commcalc/month-review` on the Roles screen would have been
// silently inert — a default read in place of the data that was meant to override it.
describe('the Month Review rides the same gate, with its OWN per-page override', () => {
  const MONTH = '/commcalc/month-review'
  const monthItem = () => ({ href: MONTH, label: 'Month Review', module: 'admin',
                             tileOnly: true } as Parameters<typeof canSeeItem>[1])

  it('is gated by this mirror rather than by a module tick of its own', () => {
    expect(REVIEW_GATED.has(MONTH)).toBe(true)
  })

  it('admits the same two tiers the Weekly Performance Review admits', () => {
    expect(canOpenWeeklyReview(perms({ scope: 'all', modules: {} }), MONTH)).toBe(true)
    expect(canOpenWeeklyReview(perms({ scope: 'market', modules: {} }), MONTH)).toBe(true)
    expect(canOpenWeeklyReview(perms({ scope: 'self', modules: {} }), MONTH)).toBe(false)
  })

  it('reads ITS OWN per-page grant, not the Weekly Review’s', () => {
    const granted = perms({ scope: 'self', modules: {}, pages: { [MONTH]: true } })
    expect(canOpenWeeklyReview(granted, MONTH)).toBe(true)
    // …and the grant does not leak sideways onto the other page
    expect(canOpenWeeklyReview(granted)).toBe(false)
  })

  it('reads ITS OWN per-page deny, so a revoked page really is revoked', () => {
    const denied = perms({ scope: 'all', modules: {}, pages: { [MONTH]: false } })
    expect(canOpenWeeklyReview(denied, MONTH)).toBe(false)
    expect(canOpenWeeklyReview(denied)).toBe(true)
  })

  it('the sidebar asks the mirror with the item’s own href', () => {
    const denied = perms({ scope: 'all', modules: {}, pages: { [MONTH]: false } })
    expect(canSeeItem(denied, monthItem())).toBe(false)
    expect(navBlockReason(denied, monthItem())).not.toBeNull()
  })

  it('is listed in the navigation, so the tile has somewhere to come from', () => {
    const hrefs = TENANT_NAV.flatMap(g => (g.items || []).map(i => i.href))
    expect(hrefs).toContain(MONTH)
  })
})
