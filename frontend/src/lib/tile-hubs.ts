// ── Tiled-hub layout resolution (dashboard-builder Phase D2, owner spec 2026-09-01) ──────────────
// PURE, DB/network-free logic shared by the generic hub route ((platform)/hub/[group]/page.tsx) and
// the drag-and-drop designer ((platform)/admin/dashboards/page.tsx). Everything here is deterministic
// and proven in frontend/scratchpad/prove_tile_hubs.mjs (verbatim re-impl, prove_nav_layout style).
//
// The MODEL: every NAV group can render as a tiled dashboard of MASTER tiles (HubTiles.tsx cards),
// each holding interior page links. WHICH tiles exist and what sits inside them is per-org CONFIG
// (backend commcalc/tile_layout.py — tenant row > house/platform-default row > null). When no row
// exists anywhere, `defaultHubGroups` auto-derives a sensible layout from the group's own NAV items,
// so every module has a working dashboard on day one with zero configuration.
//
// THE NEWLY-SHIPPED-PAGE INVARIANT (mirrors applyNavLayout's "anything unlisted keeps its natural
// place"): a saved layout never freezes a module against future pages. `mergeUnplacedItems` appends
// any visible NAV item the layout does not name to a trailing 'More' tile, so a page that ships
// after an admin designed the dashboard still appears — it is never silently unreachable.
import type { HubGroup, HubItem } from '@/components/HubTiles'
import type { NavItem, NavSub, NavLayout } from '@/lib/rbac'
// VALUE import (the only one here): `workflowTileGroups` reads the NAV rows themselves, because the
// row IS the one home for where a guided workflow lives (§CORE-58). `navPath` is rbac's own one home
// for "the path an href gates on"; re-stripping the query here would be a second copy of it.
// TENANT_NAV, not bare NAV (§38.6): a platform-only GROUP is not a tenant's menu, and reading the
// unfiltered list is what harness_super_admin_toolbox §E1 fails the build over. The per-ITEM half of
// the same gate, and every other viewer gate, stays with `hub-gate` where the caller applies it.
import { TENANT_NAV, navPath } from '@/lib/rbac'

// Canonical API layout shape — mirror of backend tile_layout.sanitize_tile_layout output.
export type TileLayoutItem = { href: string; icon?: string; label?: string; desc?: string }
export type TileLayoutTile = { title: string; icon?: string; desc?: string; items: TileLayoutItem[] }
export type TileLayout = { version: number; tiles: TileLayoutTile[] }

/** The trailing catch-all tile `mergeUnplacedItems` appends unplaced pages to. */
export const MORE_TILE = 'More'
/** Fallback glyphs when neither the layout nor the NAV item carries one. */
const ITEM_ICON = '📄'
const TILE_ICON = '🗂️'

// ── slugGroup ────────────────────────────────────────────────────────────────────────────────────
/** URL slug for a NAV group name: 'Daily Closing' → 'daily-closing', 'Targets & Coaching' →
 *  'targets-coaching'. Lowercase; every run of non-alphanumerics collapses to one '-'; no leading/
 *  trailing '-'. Deterministic + collision-free across the current NAV (all group names differ in
 *  their alphanumerics). Also used VERBATIM as the backend tile-layout `module` key, which accepts
 *  `[A-Za-z0-9][A-Za-z0-9_.:/-]{0,59}` — this alphabet is a strict subset. */
export function slugGroup(name: string): string {
  return String(name || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')
}

// ── A tileOnly ROW IS SKIPPED ONLY WHILE ITS HUB IS THERE (§CORE-06.5, owner report 2026-11-27) ───
// `tileOnly` is a PRECONDITION, not a property. rbac.ts states it as: *"the page is covered by a
// master tile on its hub dashboard, so the sidebar's default rendering SKIPS it"*. When the group's
// own hub entry is NOT among the items this viewer can see — the tenant vertical's hide-list names it
// (`core/verticals.nav_hidden`), a tenant `/admin/menu` layout hides it, its module or scopes close
// it — nothing covers the page and the skip STRANDS it: `(platform)/layout.tsx` then drops the group
// whole (`loose.length === 0 && shownSubs.length === 0`) while the route guard would still open every
// page in it. Measured 2026-11-27 on the `ups_store` vertical: 20 pages that hide-list deliberately
// left VISIBLE had no door, "Daily Incentive Rules" (mig 1072, built FOR that vertical) and
// "Target Settings" among them.
//
// This reveals NOTHING a gate hid — it only stops SKIPPING rows the gate already let through, and the
// caller is only ever asked about rows that survived the gate. The hub is READ off the group — its one
// '/hub/…' item — rather than rebuilt from its title: the two agree today (every converted group's hub
// IS '/hub/' + slugGroup(group), pinned by the tests) and reading it cannot drift if a group is renamed.
// A group that declares no hub (Store Operations → /franchise, Workforce → /storeops, Payroll & HR →
// /payroll, Marketing, Supply Ordering, Flags & Compliance, Configuration, Approvals, Chat, Reports)
// keeps a hand-woven front door or none, and is untouched: its rows skip exactly as before.
//
// Locked by `backend/harness_nav_reachability.py`, which sweeps every house vertical.

const pathOf = (href: string): string => (String(href || '').split('?')[0].replace(/\/+$/, '') || '/')

/** The group's hub DASHBOARD entry, if it declares one. A converted group declares exactly ONE '/hub/…'
 *  item and that item IS its dashboard (and equals '/hub/' + slugGroup(group), which is how
 *  (platform)/hub/[group] resolves itself — the tests pin that the two agree for every converted group).
 *  Read off the group rather than rebuilt from its title, so renaming a group cannot silently answer
 *  "no hub". A group with no '/hub/…' item keeps a hand-woven front door or none, and is left as it was. */
export function groupHubItem<T extends { href: string }>(items: T[] | undefined): T | undefined {
  return (items || []).find(it => pathOf(it.href).startsWith('/hub/'))
}

/** Does this group declare a hub dashboard at all? (false → behaviour unchanged.) */
export function groupDeclaresHub(declaredItems: { href: string }[] | undefined): boolean {
  return !!groupHubItem(declaredItems)
}

// ── THE PAGE A GROUP'S TILE OPENS (§POS-24, owner ask 2026-12-19) ─────────────────────────────────
// Owner, verbatim: *"the pos tile on the employee dashboard should show the options of using the
// register right away"*. The tile opened `/hub/point-of-sale`, a page of tiles, and Register was one
// of them — so reaching the till took two presses and a read.
//
// THE CLASS, not the instance. "Which page is this group's front door" was not a question anybody
// could answer: it was the HUB, everywhere, because `groupHubItem` was the only thing a tile builder
// could ask. A group you WORK in has a different front door from a group you browse, and that is a
// property OF THE GROUP — so it is declared on the group (`NavGroup.frontDoor`) and read here. No
// caller names a module, so this is config, never per-module code (RULE TWO).
//
// ★ NO LOCKOUT ★. The declared front door is used only when this viewer can actually open it; a
// cashier whose register page is closed, or a tenant whose vertical hides it, falls back to the hub
// exactly as today. A front door the group does not declare among its OWN items is a declaration
// error — `harness_pos_module_bar.py` fails the build over it — and at run time it is IGNORED rather
// than allowed to strand the group, because a tile that opens nothing is worse than a tile that
// opens the dashboard.
//
// Locked: the lock also fails the build if a tile builder reads `groupHubItem` where it should be
// asking this, so the two cannot drift back apart.
/** The href this group's tile should open: its declared front door when the viewer can open it,
 *  else its hub dashboard, else nothing. `visibleHrefs` are the hrefs this viewer may open — the
 *  caller's own gated list, so this function never second-guesses a gate. */
export function groupFrontDoorHref(
  group: { frontDoor?: string; items?: { href: string }[] } | undefined,
  visibleHrefs: readonly string[] | undefined,
): string | undefined {
  const items = group?.items || []
  const visible = new Set((visibleHrefs || []).map(pathOf))
  const declared = group?.frontDoor ? pathOf(group.frontDoor) : ''
  // Declared, one of the group's own items, and open to this viewer — all three, or it does not win.
  if (declared && items.some(it => pathOf(it.href) === declared) && visible.has(declared)) {
    return declared
  }
  const hub = groupHubItem(items)
  const hubPath = hub ? pathOf(hub.href) : ''
  return hubPath && visible.has(hubPath) ? hubPath : undefined
}

/** The same entries, with the group's declared front door lifted to the front (§POS-24). "Spread
 *  from left t right" is part of the ask: the group's DECLARED order drives the sidebar and the hub,
 *  where a setup wizard deliberately comes first, while on a working page the thing you work in comes
 *  first. Lifting it here rather than reordering NAV leaves every other surface byte-identical.
 *  Stable: everything else keeps its declared order, and a group with no front door is unchanged. */
export function frontDoorFirst<T extends { href: string }>(
  items: readonly T[] | undefined,
  frontDoor: string | undefined,
): T[] {
  const all = [...(items || [])]
  if (!frontDoor) return all
  const door = pathOf(frontDoor)
  const first = all.filter(it => pathOf(it.href) === door)
  return [...first, ...all.filter(it => !first.includes(it))]
}

/** May the sidebar skip this row? TRUE only while the group's hub dashboard still covers it. */
export function tileOnlySkipped(
  item: { href: string; tileOnly?: boolean },
  group: string,
  declaredItems: { href: string }[] | undefined,
  visibleItems: { href: string }[] | undefined,
  isReportCategory: boolean,
): boolean {
  if (!item?.tileOnly) return false
  // The Reports directory categories reuse the SAME item objects and deliberately show them.
  if (isReportCategory) return false
  const hub = groupHubItem(declaredItems)
  if (!hub) return true
  return (visibleItems || []).some(it => pathOf(it.href) === pathOf(hub.href))
}

// ── defaultHubGroups ─────────────────────────────────────────────────────────────────────────────
const toHubItem = (it: NavItem): HubItem => ({
  href: it.href, icon: it.icon || ITEM_ICON, label: it.label || it.href, desc: '',
})
// Deterministic one-line tile description from its items: first three labels, elided when longer.
// EXPORTED since 2026-11-29 (§CORE-56) so `lib/landing-tiles.ts` describes a module tile the same way
// a module's own hub describes its tiles — one wording rule, dereferenced, never a second copy.
export const tileDesc = (items: HubItem[]): string => {
  const labels = items.map(i => i.label).slice(0, 3)
  return labels.join(' · ') + (items.length > 3 ? ' · …' : '')
}
const mkTile = (title: string, items: HubItem[], icon?: string): HubGroup => ({
  title, icon: icon || items[0]?.icon || TILE_ICON, desc: tileDesc(items), items,
})

/**
 * Auto-derive a HubGroup[] (master tiles) for ANY nav group from its (already access-filtered)
 * items — the built-in default a module renders when no tile layout is saved anywhere. Deterministic:
 * same inputs → same tiles, always.
 *
 *   · The group HAS sub-categories (tenant NavLayout `sub` assignments — pass them via `subs`):
 *     each sub becomes one master tile (title = sub name, icon = its first item's icon); items no
 *     sub claims form a trailing '<Group> pages' tile.
 *   · No subs, BIG group (>10 items): split the natural order into 2–4 balanced chunks
 *     (⌈n/10⌉ tiles, capped at 4, floored at 2; chunk sizes differ by at most one), each tile
 *     titled by its first item's label.
 *   · No subs, small group: ONE tile titled '<Group> pages' holding everything.
 */
export function defaultHubGroups(groupName: string, items: NavItem[], subs?: NavSub[]): HubGroup[] {
  const all = items.map(toHubItem)
  const realSubs = (subs || []).filter(s => s.items.length > 0)
  if (realSubs.length) {
    const claimed = new Set(realSubs.flatMap(s => s.items.map(i => i.href)))
    const tiles = realSubs.map(s => mkTile(s.name, s.items.map(toHubItem)))
    const loose = all.filter(i => !claimed.has(i.href))
    if (loose.length) tiles.push(mkTile(`${groupName} pages`, loose))
    return tiles
  }
  if (all.length === 0) return []
  if (all.length > 10) {
    const k = Math.min(4, Math.max(2, Math.ceil(all.length / 10)))
    const base = Math.floor(all.length / k)
    const extra = all.length % k // first `extra` chunks take one more — balanced, deterministic
    const tiles: HubGroup[] = []
    let at = 0
    for (let c = 0; c < k; c++) {
      const size = base + (c < extra ? 1 : 0)
      const chunk = all.slice(at, at + size)
      at += size
      tiles.push(mkTile(chunk[0].label, chunk))
    }
    return tiles
  }
  return [mkTile(`${groupName} pages`, all)]
}

// ── Tenant-NavLayout sub-categories for ONE group ────────────────────────────────────────────────
/** The sub-categories the tenant's /admin/menu layout assigns WITHIN one group, over the given
 *  (already-filtered) items — same claim rule as applyNavLayout: an item nests only when ITS OWN
 *  override names a `sub`, and sub order honors `layout.subOrder[group]` ("listed first, natural
 *  order after"). Lets defaultHubGroups turn the tenant's own menu sub-headings into master tiles. */
export function subsFromNavLayout(groupName: string, items: NavItem[], layout?: NavLayout): NavSub[] {
  const ov = layout?.items
  if (!ov) return []
  const names: string[] = []
  const byName: Record<string, NavItem[]> = {}
  for (const it of items) {
    const s = (ov[it.href]?.sub || '').trim()
    if (!s) continue
    if (!byName[s]) { byName[s] = []; names.push(s) }
    byName[s].push(it)
  }
  const want = layout?.subOrder?.[groupName]
  const ranked = !want?.length ? names : [...names].sort((a, b) => {
    const ia = want.indexOf(a), ib = want.indexOf(b)
    if (ia === -1 && ib === -1) return names.indexOf(a) - names.indexOf(b)
    if (ia === -1) return 1
    if (ib === -1) return -1
    return ia - ib
  })
  return ranked.map(name => ({ name, items: byName[name] }))
}

// ── NAV-declared default tiles (index §38) ───────────────────────────────────────────────────────
/** The built-in tiling a group DECLARES on its own items (`NavItem.tile`), as sub-categories in
 *  first-appearance order — handed to defaultHubGroups when the tenant menu names no sub. Items with
 *  no `tile` stay loose (the trailing '<Group> pages' tile). Precedence stays: saved layout > tenant
 *  menu subs > these > auto-chunking. PURE. */
export function subsFromItemTiles(items: NavItem[]): NavSub[] {
  const names: string[] = []
  const byName: Record<string, NavItem[]> = {}
  for (const it of items) {
    const t = (it.tile || '').trim()
    if (!t) continue
    if (!byName[t]) { byName[t] = []; names.push(t) }
    byName[t].push(it)
  }
  return names.map(name => ({ name, items: byName[name] }))
}

// ── A GUIDED WORKFLOW IS ITS OWN TILE, IN THE GROUP ITS ROW DECLARES (index §CORE-58) ────────────
// Owner, 2026-11-30: *"make schduling and payroll workflos as a separate tiles under
// schdueling and payroll & hr respectively"*.
//
// THE CLASS, not the instance. The instance is "the payroll-run board is a card inside the Workforce
// hub's Schedule tile". The class is that **"which group does a workflow belong to" was answered
// twice** — by the row's position in NAV, and by whichever hub page's hand-written `GROUPS` literal
// listed it — and the two could disagree with nothing failing. So the NAV ROW is the one home
// (`NavItem.workflow` / `tile` / `blurb`, see rbac.ts) and both hand-woven hubs read it here. The
// two `/hub/…` paths above are untouched: a group with a designed dashboard already resolves its
// tiles through `subsFromItemTiles`, which is the same fact read by the other door.
/** The guided-workflow master tiles of one hand-woven hub page (`/storeops`, `/payroll`): one tile
 *  per workflow row the hub's OWN NAV group declares, in NAV order.
 *
 *  The group is READ off the hub path — the group that carries this page as an item — rather than
 *  passed in beside it, because a second spelling of "this hub belongs to that group" is the very
 *  copy this function exists to remove. Each tile holds exactly ONE item, its board, which is how
 *  `HubTiles` renders it as a card that navigates directly instead of expanding. A hub no group
 *  declares gets `[]`: a navigation aid that guesses is worse than one that is absent (§CORE-54).
 *  Gating is NOT done here — the caller passes the result through `hub-gate.gateHubGroups`, the one
 *  home for "may this viewer open it" (§CORE-06, harness_hub_viewer_gate). PURE. */
export function workflowTileGroups(hubPath: string): HubGroup[] {
  const path = navPath(String(hubPath || ''))
  if (!path || path === '/') return []
  const group = TENANT_NAV.find(g => g.items.some(it => navPath(it.href) === path))
  if (!group) return []
  const out: HubGroup[] = []
  for (const it of group.items) {
    const key = (it.workflow || '').trim()
    const title = (it.tile || '').trim()
    if (!key || !title) continue
    const desc = (it.blurb || '').trim()
    out.push({ title, icon: it.icon, desc,
               items: [{ href: it.href, icon: it.icon, label: it.label, desc }] })
  }
  return out
}

// ── layout ⇄ HubGroup converters ─────────────────────────────────────────────────────────────────
/**
 * Saved API layout → renderable HubGroup[]. `visibleItems` are the caller-visible NAV items of the
 * group (canSeeItem/cap/carrier-filtered): a layout item whose href is NOT among them is DROPPED —
 * that is exactly how a designed dashboard stays per-role RBAC-gated (an admin's layout can name a
 * page a store rep may not see; the rep's render simply omits it). Pass `keepUnknown` (designer
 * only) to instead keep such items visible as raw hrefs, so loading + resaving a layout that names
 * a since-renamed page never silently deletes the admin's own design. Metadata precedence per
 * field: the layout's own label/icon/desc win; the NAV item fills the gaps. Tiles left with zero
 * items are dropped (never a dead card), except under keepUnknown where the designer shows them.
 */
export function layoutToHubGroups(
  layout: TileLayout | null | undefined, visibleItems: NavItem[], opts?: { keepUnknown?: boolean },
): HubGroup[] {
  if (!layout || !Array.isArray(layout.tiles)) return []
  const byHref = new Map(visibleItems.map(it => [it.href, it]))
  const groups: HubGroup[] = []
  for (const t of layout.tiles) {
    const items: HubItem[] = []
    for (const raw of t.items || []) {
      const nav = byHref.get(raw.href)
      if (!nav && !opts?.keepUnknown) continue
      items.push({
        href: raw.href,
        icon: raw.icon || nav?.icon || ITEM_ICON,
        label: raw.label || nav?.label || raw.href,
        desc: raw.desc || '',
      })
    }
    if (!items.length && !opts?.keepUnknown) continue
    groups.push({
      title: t.title || 'Untitled tile',
      icon: t.icon || items[0]?.icon || TILE_ICON,
      desc: t.desc || '',
      items,
    })
  }
  return groups
}

/** Renderable/designed HubGroup[] → the API layout to PUT. Empty-string icon/desc are omitted so
 *  the stored JSON stays minimal and round-trips through the backend sanitizer byte-stably. */
export function hubGroupsToLayout(groups: HubGroup[]): TileLayout {
  return {
    version: 1,
    tiles: groups.map(g => ({
      title: g.title,
      ...(g.icon ? { icon: g.icon } : {}),
      ...(g.desc ? { desc: g.desc } : {}),
      items: g.items.map(it => ({
        href: it.href,
        ...(it.icon ? { icon: it.icon } : {}),
        ...(it.label ? { label: it.label } : {}),
        ...(it.desc ? { desc: it.desc } : {}),
      })),
    })),
  }
}

// ── mergeUnplacedItems — the newly-shipped-page invariant ────────────────────────────────────────
/**
 * Append every visible NAV item the layout does not name to a trailing 'More' tile, so a page that
 * ships AFTER a dashboard was designed still surfaces (a saved layout must never freeze a module).
 * PURE: returns the input array untouched (same reference) when nothing is missing; otherwise a new
 * array where an existing 'More' tile (if any) gains the strays, else one is created at the end.
 */
export function mergeUnplacedItems(groups: HubGroup[], navItems: NavItem[]): HubGroup[] {
  const placed = new Set(groups.flatMap(g => g.items.map(i => i.href)))
  const missing = navItems.filter(it => !placed.has(it.href))
  if (!missing.length) return groups
  const strays = missing.map(toHubItem)
  const at = groups.findIndex(g => g.title === MORE_TILE)
  if (at >= 0) {
    return groups.map((g, i) => (i === at ? { ...g, items: [...g.items, ...strays] } : g))
  }
  return [...groups, {
    title: MORE_TILE, icon: TILE_ICON,
    desc: 'Pages in this module not yet placed on a tile.', items: strays,
  }]
}
