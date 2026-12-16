import type { MePayload } from '@/api/core'

// ── WHICH MODULES THE PHONE OFFERS (index §CORE-96) ──────────────────────────────────────────────
//
// OWNER, 2026-12-16: *"nylogistics barcode rscue is not on the app"*, then *"it is on teh desktop
// not on teh ios ap or android"*.
//
// THE CLASS, stated once so nobody re-derives it. "What may a store person reach" is declared ONCE,
// on the server: `backend/app/core/rep_surface.py` says which surfaces belong to an individual
// contributor, and the tenant's declared BUSINESS TYPE (`core.tenant_vertical.nav_hidden`, mig 1136)
// says which of them this kind of business does at all. The web dereferences both. The phone held a
// SECOND, hand-written answer — the module registry — and a second answer is free to disagree with
// the first in either direction:
//
//   · a surface the platform declares for a store person is simply ABSENT from the phone. That is
//     the reported defect: barcode rescue has been a declared rep tile since 2026-11-20 and NY
//     LOGISTICS rescued five packages on the web the morning this was reported, while the app it is
//     most needed on — the one with the camera, held at the counter — did not know it existed.
//   · a surface the business type HIDES is still offered by the phone. That is the sibling found in
//     the same pass: before this module, no mobile module subtracted `nav_hidden` at all.
//
// So the app decides nothing and dereferences everything. A module names the platform address of the
// same surface (`ModuleDef.webPath`) and its surface key (`ModuleDef.surfaceKey`), and the answer is
// composed from two facts the server already sends on `GET /core/me`:
//
//   1. `tenant.vertical.nav_hidden` — the tenant's own business type. Applies to EVERY viewer,
//      manager included, because what kind of business this is was never a question about a role.
//   2. `permissions.rep_surface.tiles` — present only for a viewer the server confined or landed,
//      and then it is exhaustive. A grant there is a MAXIMUM, never a mandate (§CORE-33.6), so its
//      absence from the payload subtracts nothing and its presence can only subtract.
//
// NOTHING HERE SPELLS A TENANT, A ROLE OR A VERTICAL KEY (RULE TWO). What it does hold is the
// MATCHING RULE, mirrored character-for-character in behaviour from
// `frontend/src/lib/rbac.hrefHiddenByVertical` — the phone must keep this promise itself because it
// can run a bundle older than the server, the same reason `lib/company-label.ts` exists (§CORE-26).
// `backend/harness_mobile_rep_surface_parity.py` fails the build if the two rules stop agreeing, or
// if a declared rep tile gains no mobile counterpart and no stated excuse.

/** One tile as `/core/me` ships it inside `permissions.rep_surface`. */
export type RepTile = { key?: string; label?: string; icon?: string; page?: string | null; what?: string }

/** The shape `moduleOffered` needs of a module. The registry's `ModuleDef` satisfies it; written
 *  structurally so this file imports nothing from the registry and the registry can import it. */
export type OfferableModule = {
  /** The platform address of the same surface, e.g. `/storeops/dropoff-barcode`. */
  webPath?: string
  /** The `rep_surface` surface key this module is the phone's half of, when there is one. */
  surfaceKey?: string
}

/**
 * Is this platform address hidden by the tenant's declared business type?
 *
 * THE RULE IS THE WEB'S, not a second one: a bare entry hides the page AND its subtree, an entry
 * ending `$` pins that page alone, a query string and trailing slashes are ignored, and a shared
 * prefix is not a parent (`/pos` must never hide `/positions`). No declaration hides nothing.
 */
export function hiddenByBusinessType(href: string, navHidden: string[] | undefined | null): boolean {
  const h = ((href || '').split('?')[0].replace(/\/+$/, '')) || '/'
  for (const p of navHidden || []) {
    if (p.endsWith('$')) {
      if (h === (p.slice(0, -1).replace(/\/+$/, '') || '/')) return true
    } else {
      const q = p.replace(/\/+$/, '')
      if (h === q || h.startsWith(q + '/')) return true
    }
  }
  return false
}

/** The business type's hidden-page list as the server sent it, or undefined for a payload that
 *  carries none (an older server, a tenant with no vertical) — which subtracts nothing. */
export function navHiddenOf(me: MePayload | null): string[] | undefined {
  const tenant = (me as { tenant?: { vertical?: { nav_hidden?: unknown } | null } } | null)?.tenant
  const hidden = tenant?.vertical?.nav_hidden
  return Array.isArray(hidden) ? (hidden.filter((x) => typeof x === 'string') as string[]) : undefined
}

/**
 * The tiles the server published for this viewer, or `null` when it published none.
 *
 * `null` and `[]` are DIFFERENT answers and conflating them is the trap: `/me` carries no
 * `rep_surface` at all for a viewer who is neither confined nor landed — every manager — so reading
 * that absence as "no tiles" would empty the home screen for them. Only a payload that really
 * carries a tiles ARRAY is treated as an answer.
 */
export function repSurfaceTiles(me: MePayload | null): RepTile[] | null {
  const rs = (me?.permissions as { rep_surface?: unknown } | undefined)?.rep_surface
  if (!rs || typeof rs !== 'object') return null
  const tiles = (rs as { tiles?: unknown }).tiles
  if (!Array.isArray(tiles)) return null
  return tiles.filter((t) => t && typeof t === 'object') as RepTile[]
}

/** Did the server list this surface among the viewer's tiles? Matched by surface KEY first, and by
 *  the page address as a fallback, so a tile shipped without a key still resolves. */
function listedForViewer(m: OfferableModule, tiles: RepTile[]): boolean {
  return tiles.some(
    (t) =>
      (m.surfaceKey != null && t.key === m.surfaceKey) ||
      (m.webPath != null && t.page != null && String(t.page).replace(/\/+$/, '') === m.webPath.replace(/\/+$/, '')),
  )
}

/**
 * May this login be offered this module on the phone?
 *
 * The three subtractions, in order, each from a fact the server sent:
 *   1. not provisioned → nothing at all (unchanged);
 *   2. the tenant's business type hides this surface → withheld from EVERY viewer of that tenant;
 *   3. this module IS a declared rep surface (`surfaceKey`), the server published a tile list for
 *      this viewer, and this surface is not on it → withheld.
 *
 * A module with no `webPath` is left to 1 alone: a phone-only screen has no platform address for a
 * business type to hide, and inventing one would read as "hidden by a declaration nobody made".
 *
 * ★ WHY 3 ASKS FOR A `surfaceKey` FIRST, which is the subtlety worth not re-deriving. A published
 * tile list is exhaustive about the surfaces `rep_surface` DECLARES, and silent about everything
 * else. POS, CRM and the rep's own HR record are not surfaces in that vocabulary at all — they are
 * native modules with no entry in `SURFACES` — so reading their absence from a tile list as a
 * refusal would take three working modules off every confined rep's phone on the strength of a
 * question the declaration was never asked. Absence of a key means "not covered here", never
 * "refused here"; the server still gates each of those at its own route.
 */
export function moduleOffered(m: OfferableModule, me: MePayload | null): boolean {
  if (!me?.provisioned) return false
  if (!m.webPath) return true
  if (hiddenByBusinessType(m.webPath, navHiddenOf(me))) return false
  if (m.surfaceKey) {
    const tiles = repSurfaceTiles(me)
    if (tiles !== null && !listedForViewer(m, tiles)) return false
  }
  return true
}
