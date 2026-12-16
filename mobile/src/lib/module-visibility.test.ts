// WHICH MODULES DOES THE PHONE OFFER — the client half of §CORE-96.
//
// THE DEFECT (owner, 2026-12-16): *"nylogistics barcode rscue is not on the app ... it is on teh
// desktop not on teh ios ap or android"*. Barcode rescue is declared a REP TILE by
// `backend/app/core/rep_surface.py` and it is a UPS-counter job the business type already places
// (mig 1136): NY LOGISTICS is `ups_store` and gets it, the three wireless tenants do not. The web
// obeys all of that. The phone obeyed none of it, because `src/modules/registry.ts` was a SECOND,
// hand-written answer to "what may a store person reach" that did not know the surface existed.
//
// THE CLASS, which is what these tests pin: a module list the app writes itself can go stale against
// the server's declaration in SILENCE, in both directions —
//   · a surface the platform declares for a store person is simply absent from the phone (the
//     reported defect), and
//   · a surface the tenant's BUSINESS TYPE hides is still offered by the phone (the sibling: before
//     this change, no mobile module subtracted `tenant.vertical.nav_hidden` at all, so a UPS Store
//     tenant's phone offered commission screens their own web app hides).
//
// So the app stops deciding and starts DEREFERENCING. Every module names the platform address of the
// same surface (`webPath`), and visibility is composed from facts the SERVER sent on `/core/me`:
// `tenant.vertical.nav_hidden` (the business type) and `permissions.rep_surface.tiles` (what a
// confined employee may reach). No role name, no tenant name, no vertical key is spelled here — the
// matching RULE is mirrored from `frontend/src/lib/rbac.hrefHiddenByVertical`, and
// `backend/harness_mobile_rep_surface_parity.py` fails the build if the two stop agreeing.
import { describe, expect, it } from 'vitest'

import type { MePayload } from '@/api/core'
import { MODULES, NO_WEB_TWIN, ROADMAP_MODULES } from '@/modules/registry'
import { hiddenByBusinessType, moduleOffered, repSurfaceTiles } from './module-visibility'

/** A `/core/me` payload, built the way the server builds it. */
function me(over: Partial<MePayload> = {}): MePayload {
  return {
    provisioned: true,
    user: { id: 'u1', email: 'rep@example.com' },
    permissions: {},
    ...over,
  } as MePayload
}

const mod = (key: string) => {
  const m = MODULES.find((x) => x.key === key)
  if (!m) throw new Error(`no module ${key} in the registry`)
  return m
}

// ── The matching rule, mirrored from the web ─────────────────────────────────────────────────────
describe('hiddenByBusinessType', () => {
  it('hides an exactly-named page', () => {
    expect(hiddenByBusinessType('/storeops/dropoff-barcode', ['/storeops/dropoff-barcode'])).toBe(true)
  })
  it('hides everything under a named page, because a subtree entry includes its children', () => {
    expect(hiddenByBusinessType('/commcalc/asset/aging', ['/commcalc/asset'])).toBe(true)
  })
  it('a $ anchor pins the page itself and spares its children — the web rule exactly', () => {
    expect(hiddenByBusinessType('/commcalc', ['/commcalc$'])).toBe(true)
    expect(hiddenByBusinessType('/commcalc/targets', ['/commcalc$'])).toBe(false)
  })
  it('does not treat a shared prefix as a parent (/pos must not hide /positions)', () => {
    expect(hiddenByBusinessType('/positions', ['/pos'])).toBe(false)
  })
  it('hides nothing when the tenant declared no business type', () => {
    expect(hiddenByBusinessType('/storeops/dropoff-barcode', undefined)).toBe(false)
    expect(hiddenByBusinessType('/storeops/dropoff-barcode', [])).toBe(false)
  })
  it('ignores a query string and a trailing slash, as the web does', () => {
    expect(hiddenByBusinessType('/storeops/dropoff-barcode/?x=1', ['/storeops/dropoff-barcode'])).toBe(true)
  })
})

// ── What the server said a confined employee may reach ───────────────────────────────────────────
describe('repSurfaceTiles', () => {
  it('reads the tiles the server sent', () => {
    const p = me({ permissions: { rep_surface: { confined: true, tiles: [{ key: 'dropoff', page: '/storeops/dropoff-barcode' }] } } })
    expect(repSurfaceTiles(p)?.map((t) => t.key)).toEqual(['dropoff'])
  })
  it('is null — not an empty list — when the payload carries no rep_surface at all', () => {
    // A manager is neither confined nor landed, so `/me` carries no rep_surface. Reading that
    // absence as "no tiles" would hide every module from every manager.
    expect(repSurfaceTiles(me())).toBeNull()
    expect(repSurfaceTiles(null)).toBeNull()
  })
  it('is null when rep_surface arrives in a shape this bundle does not understand', () => {
    expect(repSurfaceTiles(me({ permissions: { rep_surface: { confined: true } } }))).toBeNull()
    expect(repSurfaceTiles(me({ permissions: { rep_surface: 'yes' } }))).toBeNull()
  })
})

// ── The whole decision ───────────────────────────────────────────────────────────────────────────
describe('moduleOffered', () => {
  const upsStore = { vertical: { key: 'ups_store', nav_hidden: ['/commcalc/asset', '/commcalc$'] } }
  const wireless = { vertical: { key: 'wireless_retail', nav_hidden: ['/storeops/dropoff-barcode'] } }

  it('offers nothing to a login that is not provisioned', () => {
    expect(moduleOffered(mod('dropoff'), me({ provisioned: false, tenant: upsStore } as Partial<MePayload>))).toBe(false)
  })

  // ── The reported defect, as a regression ───────────────────────────────────────────────────────
  it('offers barcode rescue to a UPS-counter tenant (the reported defect)', () => {
    expect(moduleOffered(mod('dropoff'), me({ tenant: upsStore } as Partial<MePayload>))).toBe(true)
  })
  it('offers it to that tenant’s CONFINED rep, because the server listed the tile', () => {
    const p = me({
      tenant: upsStore,
      permissions: { rep_surface: { confined: true, tiles: [{ key: 'dropoff', page: '/storeops/dropoff-barcode' }] } },
    } as Partial<MePayload>)
    expect(moduleOffered(mod('dropoff'), p)).toBe(true)
  })

  // ── The sibling: the phone ignored the business type entirely ──────────────────────────────────
  it('withholds barcode rescue from a wireless tenant, because their business type hides the page', () => {
    expect(moduleOffered(mod('dropoff'), me({ tenant: wireless } as Partial<MePayload>))).toBe(false)
  })
  it('withholds it from that wireless tenant’s MANAGER too — a business type is not a role', () => {
    const p = me({ tenant: wireless, permissions: { scope: 'all' } } as Partial<MePayload>)
    expect(moduleOffered(mod('dropoff'), p)).toBe(false)
  })
  it('is the MECHANISM and not a rule about one module — any module’s page can be hidden', () => {
    // Not barcode rescue. `ups_store` really does hide `/commcalc/targets$` and
    // `/commcalc/targets/accessories$` in production, and really does NOT hide
    // `/commcalc/targets/my`, which is where the rep's own targets live — so the Earnings module
    // stays offered to a UPS-counter tenant, and is withheld the day its own page is named.
    expect(moduleOffered(mod('earnings'), me({ tenant: upsStore } as Partial<MePayload>))).toBe(true)
    const named = { vertical: { key: 'ups_store', nav_hidden: ['/commcalc/targets'] } }
    expect(moduleOffered(mod('earnings'), me({ tenant: named } as Partial<MePayload>))).toBe(false)
  })

  // ── A grant is a MAXIMUM, never a mandate (§CORE-33.6) ─────────────────────────────────────────
  it('withholds a surface the server did not list for a confined employee', () => {
    const p = me({
      tenant: upsStore,
      permissions: { rep_surface: { confined: true, tiles: [{ key: 'closing', page: '/closing/submit' }] } },
    } as Partial<MePayload>)
    expect(moduleOffered(mod('dropoff'), p)).toBe(false)
    // …and still offers the one it DID list.
    expect(moduleOffered(mod('closing'), p)).toBe(true)
  })

  it('does NOT read a tile list as a refusal of a module that declaration never covers', () => {
    // POS, CRM and the rep's own HR record have no `rep_surface` entry at all, so a published tile
    // list is silent about them — not negative. Treating silence as a refusal would take three
    // working modules off every confined rep's phone. Each is still gated at its own route.
    const p = me({
      permissions: { rep_surface: { confined: true, tiles: [{ key: 'dropoff', page: '/storeops/dropoff-barcode' }] } },
    } as Partial<MePayload>)
    for (const key of ['pos', 'crm', 'hr']) {
      expect(mod(key).surfaceKey).toBeUndefined()
      expect(moduleOffered(mod(key), p)).toBe(true)
    }
  })

  it('leaves a module with no platform address to the tenant and the login alone', () => {
    // Every module declares one today; this pins the behaviour if one ever cannot (a phone-only
    // screen with no web twin), so it never reads as "hidden by a business type nobody asked".
    const phoneOnly = { ...mod('timeclock'), webPath: undefined }
    expect(moduleOffered(phoneOnly, me({ tenant: wireless } as Partial<MePayload>))).toBe(true)
  })

  it('behaves exactly as it did before when the payload carries no tenant (older server)', () => {
    for (const m of MODULES) expect(moduleOffered(m, me())).toBe(true)
  })
})

// ── The registry itself ──────────────────────────────────────────────────────────────────────────
describe('the registry', () => {
  it('carries barcode rescue, pointed at a real route and the platform page it mirrors', () => {
    const d = mod('dropoff')
    expect(d.route).toBe('/dropoff')
    expect(d.webPath).toBe('/storeops/dropoff-barcode')
    expect(d.surfaceKey).toBe('dropoff')
    expect(d.comingSoon).toBeFalsy()
  })
  it('names the platform address of every module, or states why it has none', () => {
    // A module with no `webPath` has nothing for a business type to place, so that has to be a
    // stated fact and not a field somebody forgot. Today one module is in that position: the rep's
    // own paperwork resolves the person from their token and has no web page at all.
    for (const m of MODULES) {
      if (typeof m.webPath === 'string') continue
      expect(Object.keys(NO_WEB_TWIN)).toContain(m.key)
    }
  })
  it('does not advertise barcode rescue as "coming soon" as well', () => {
    // A roadmap tile for something that has arrived sends a rep looking in the wrong place.
    for (const r of ROADMAP_MODULES) expect(r.id).not.toContain('dropoff')
  })
})
