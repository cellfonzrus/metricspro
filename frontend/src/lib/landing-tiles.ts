// ── THE TILED LANDING PAGE — ONE home (owner 2026-11-29, index §CORE-56) ─────────────────────────
//
// OWNER 2026-11-29: *"make the landing page of the app.metricspro.com as tiled instead of the
// modules on the left and data on the right, the modules will stay on the left but priorty tiles
// will be displayed on the main page, a checkbox against each module on the left will either display
// that tile or hide that tile to reduce clutter"*.
//
// WHAT THIS FILE IS. The ONE answer to "which module tiles does this viewer's landing page carry,
// and which does the sidebar offer a checkbox for". Both the landing ((platform)/home/page.tsx) and
// the sidebar's checkboxes ((platform)/layout.tsx) read THESE functions — they are not two lists
// that happen to agree, which is the duplicate defect CLAUDE.md forbids and the one this class of
// feature invites (the checkbox and the tile are the same fact seen twice).
//
// WHAT IT IS NOT. It is NOT a gate and it answers no permission question. Every module and every
// page reaching it has ALREADY been through `lib/hub-gate.useHubGate` — the one home for "may this
// viewer open this page from a tile" (owner report 2026-10-14). That separation is deliberate and is
// what makes the cross-tenant property provable: this file can only ever emit hrefs its caller
// handed it, so one tenant's pages cannot appear on another tenant's landing however this file is
// wrong. `prove_landing_tiles.mjs` §E pins exactly that.
//
// IT IS ALSO NOT THE REP LANDING. A confined employee and a store manager already land on a tiled
// page of their OWN things (`rbac.REP_LANDING` = '/my', server-declared by
// `backend/app/core/rep_surface`, index §CORE-33). That page answers "what are MY things"; this one
// answers "which MODULES do I have". Different questions, so a sibling page — but the two share
// their gate (`hub-gate`), their renderer (`components/HubTiles`) and the rule that a tile's href is
// an ADDRESS, never a permission pattern (§CORE-33.2, `isAddress` below).
//
// PURE, with no runtime import outside `src/lib`, so `prove_landing_tiles.mjs` drives the SHIPPED
// code rather than a re-implementation of it.
import { groupFrontDoorHref, tileDesc } from '@/lib/tile-hubs'
import type { HubGroup, HubItem } from '@/components/HubTiles'

/** The landing route. DEREFERENCED from `rbac.MODULE_LANDING`, which is where every route this
 *  frontend must name once is declared (REP_LANDING is its neighbour) — re-exported here only so a
 *  consumer of this feature needs one import. `harness_landing_tiles_lock.py` fails the build if the
 *  literal '/home' is typed anywhere a second time. */
export { MODULE_LANDING as LANDING_PAGE } from '@/lib/rbac'

/** The per-user preference key under which this is stored (`core.user_ui_pref.pref_key`, mig 1139).
 *  The backend's allow-list (`core/user_ui_pref.ALLOWED_KEYS`) must agree, and the lock checks it. */
export const LANDING_PREF_KEY = 'landing'

/** How many modules a stored preference may name. A viewer has ~25; the bound is only so a tampered
 *  or corrupted row cannot make a page do unbounded work. */
const MAX_HIDDEN = 500
/** The longest module name a stored preference may carry (the longest house group name is ~24). */
const MAX_NAME = 120

/** The per-user landing preference, EXACTLY as stored and as read. Two declared fields and no more:
 *  an unknown key never survives normalization, because this is a declared preference and not a
 *  free-form per-user blob store. */
export type LandingPref = {
  /** HOUSE group names whose tile this user has turned off. */
  hidden_modules: string[]
  /** The user's sidebar pin (see `lib/sidebar-mode.sidebarRail`). */
  sidebar_pinned: boolean
}

/** The default EVERY viewer gets until they choose otherwise, and what a failed read degrades to:
 *  every module tile shown, sidebar pinned open. That is byte-for-byte today's behaviour, so the
 *  landing is never blank and the menu never starts as an unexplained rail. */
export const LANDING_PREF_DEFAULT: LandingPref = { hidden_modules: [], sidebar_pinned: true }

/** One module, as the caller's gate left it. */
export type LandingModule = {
  /** The HOUSE group name — the preference key. Stable under a tenant renaming its menu, which is
   *  why the nickname is a separate field: keying on what the viewer sees would silently forget the
   *  user's choice the day an admin renames the group. */
  group: string
  /** What this viewer sees the module called (the tenant's own nav nickname, else the house name). */
  label: string
  /** The module's glyph, from the nav's one home. */
  icon: string
  /** The module's own dashboard, when it declares one AND this viewer may open it; else null. */
  door: string | null
  /** The module's pages this viewer may open — ALREADY gated, dashboard excluded. */
  items: { href: string; label: string; icon?: string }[]
}

/** One row of the sidebar's show/hide switches. */
export type LandingChoice = {
  /** The HOUSE group name — what `setModuleShown` takes and what is stored. */
  group: string
  /** What the viewer sees. */
  label: string
  /** Is this module's tile on the landing page right now? */
  shown: boolean
  /** How many ways in the tile carries, for the switch's hint. */
  pages: number
}

const ITEM_ICON = '📄'
const TILE_ICON = '🗂️'

// ── A TILE HREF IS AN ADDRESS, NEVER A PERMISSION PATTERN ────────────────────────────────────────
// §CORE-33.2 (PR #754): the rep landing published `SURFACES[…]["pages"][0]` verbatim as a tile's
// href, and a `pages` entry is the page GRAMMAR — `/employee/**` means "that page and everything
// below it". Three of six tiles linked to a literal pattern and 404'd on every tenant, and no gate
// caught it because `page_allowed('/employee/**')` answers True: the `/**` reads as a CHILD of
// `/employee`. The PERMISSION and the SHAPE are two questions, so this file asks the second one of
// every href it is handed, and drops what is not an address rather than publishing a dead link.
/** Is this an in-app address a link can actually open? */
export function isAddress(href: string): boolean {
  const h = String(href || '')
  if (!h.startsWith('/')) return false        // relative, or an off-site URL
  if (h.startsWith('//')) return false        // protocol-relative — leaves the app
  if (/[*?]/.test(h.split('?')[0])) return false   // a pattern, not a page (the § CORE-33.2 defect)
  return true
}

// ── the stored preference ────────────────────────────────────────────────────────────────────────
/** Coerce anything at all into a LandingPref. Shape errors degrade to the DEFAULT rather than to a
 *  blank landing: a corrupt row must not be able to hide a viewer's whole app. Idempotent. */
export function normalizeLandingPref(raw: unknown): LandingPref {
  const r = (raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {}) as Record<string, unknown>
  const seen = new Set<string>()
  const hidden: string[] = []
  const list = Array.isArray(r.hidden_modules) ? r.hidden_modules : []
  for (const v of list) {
    if (typeof v !== 'string') continue
    const name = v.trim()
    if (!name || name.length > MAX_NAME || seen.has(name)) continue
    seen.add(name)
    hidden.push(name)
    if (hidden.length >= MAX_HIDDEN) break
  }
  return {
    hidden_modules: hidden,
    // Anything that is not a real `false` means pinned: a browser ahead of (or behind) its backend,
    // a missing row and a tampered value all land on today's behaviour.
    sidebar_pinned: r.sidebar_pinned === false ? false : true,
  }
}

/** Is this module's tile on the landing page? A module the preference has never heard of is SHOWN —
 *  hiding is opt-in, so a module that ships after the user saved a preference cannot silently vanish
 *  (the same invariant `tile-hubs.mergeUnplacedItems` keeps for a newly-shipped page). */
export function moduleShown(pref: LandingPref, group: string): boolean {
  return !normalizeLandingPref(pref).hidden_modules.includes(group)
}

/** Turn one module's tile on or off. PURE — returns a new preference and never touches the input. */
export function setModuleShown(pref: LandingPref, group: string, shown: boolean): LandingPref {
  const p = normalizeLandingPref(pref)
  const name = String(group || '').trim()
  if (!name) return p
  const has = p.hidden_modules.includes(name)
  if (shown === !has) return p
  return {
    ...p,
    hidden_modules: shown ? p.hidden_modules.filter(g => g !== name)
                          : [...p.hidden_modules, name].slice(0, MAX_HIDDEN),
  }
}

// ── the tiles ────────────────────────────────────────────────────────────────────────────────────
/** One module's interior links: its dashboard first (when it has one), then its pages. Every href
 *  asked `isAddress`; a module left with no way in gets no tile at all, because a card that opens
 *  nothing is the dead tile §CORE-06.5 and §CORE-33.2 were both about. */
function tileItems(m: LandingModule): HubItem[] {
  const items: HubItem[] = []
  const seen = new Set<string>()
  const door = m.door && isAddress(m.door) ? m.door : null
  if (door) {
    seen.add(door)
    items.push({ href: door, icon: m.icon || TILE_ICON, label: `${m.label} dashboard`,
                 desc: `Everything in ${m.label}, tiled.` })
  }
  for (const it of m.items || []) {
    if (!isAddress(it.href) || seen.has(it.href)) continue
    seen.add(it.href)
    items.push({ href: it.href, icon: it.icon || ITEM_ICON, label: it.label || it.href, desc: '' })
  }
  return items
}

/** THE landing page's tiles, in nav order, for this viewer and this preference.
 *  @param mods  the viewer's modules, ALREADY gated by `lib/hub-gate` — see the header: this
 *               function answers no permission question and can emit nothing its caller withheld. */
export function moduleTiles(mods: LandingModule[], pref: LandingPref): HubGroup[] {
  const p = normalizeLandingPref(pref)
  const out: HubGroup[] = []
  for (const m of mods || []) {
    if (p.hidden_modules.includes(m.group)) continue
    const items = tileItems(m)
    if (!items.length) continue
    out.push({ title: m.label || m.group, icon: m.icon || TILE_ICON, desc: tileDesc(items), items })
  }
  return out
}

/** THE sidebar's show/hide switches — the same modules, the same order, whether shown or hidden, so
 *  a module a viewer turned off is still the one place they can turn it back on. A module with no
 *  way in offers no switch: there would be nothing to show. */
export function moduleChoices(mods: LandingModule[], pref: LandingPref): LandingChoice[] {
  const p = normalizeLandingPref(pref)
  const out: LandingChoice[] = []
  for (const m of mods || []) {
    const n = tileItems(m).length
    if (!n) continue
    out.push({ group: m.group, label: m.label || m.group,
               shown: !p.hidden_modules.includes(m.group), pages: n })
  }
  return out
}

/** The page this module's TILE opens. Asks `tile-hubs.groupFrontDoorHref` (§POS-24's one home),
 *  which answers the group's DECLARED front door when the viewer can open it and its hub dashboard
 *  otherwise — so a group you work in opens the surface you work on, and every group that declares
 *  no front door answers exactly what it answered before. Read off the group's declared items rather
 *  than rebuilt from '/hub/' + slug, so renaming a group cannot silently answer "no dashboard".
 *  @param group the NAV group itself: `frontDoor` is a property OF THE GROUP, not of its items.
 *  @param canOpen the caller's gate — `hub-gate.canOpen`, never a predicate written here. */
export function moduleDoor(
  group: { frontDoor?: string; items?: { href: string }[] } | undefined,
  canOpen: (href: string) => boolean,
): string | null {
  // The gate is asked ONCE per candidate and the answer handed to the resolver, so the door and the
  // bar cannot disagree about what this viewer may open.
  const visible = (group?.items || []).map(it => it.href).filter(h => isAddress(h) && canOpen(h))
  return groupFrontDoorHref(group, visible) || null
}
