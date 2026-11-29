'use client'
// ── "WHICH MODULES DOES THIS VIEWER HAVE?" — ONE home (owner 2026-11-29, index §CORE-56) ─────────
//
// The tiled landing page draws one tile per module; the sidebar puts a checkbox beside each module
// that shows or hides that tile. Those are the SAME list, seen in two places — so they are derived
// once, here, and both surfaces read this hook. Two derivations would be the duplicate defect
// CLAUDE.md names, and the symptom would be the worst kind: a checkbox for a tile that does not
// exist, or a tile with no way to turn it off.
//
// THE GATE IS NOT HERE. Every module and page this returns has been through
// `lib/hub-gate.useHubGate` — the one home for "may this viewer open this page from a tile" (owner
// report 2026-10-14) — and nothing in this file widens it. What this file adds is only SHAPE: the
// tenant's own wording, the tenant's own menu arrangement, and the module's front door.
//
// EVERY TENANT, BY CONSTRUCTION (owner directive 2026-10-30). Nothing here is a house default
// standing in for a tenant's vocabulary: the module's displayed name comes from THIS tenant's
// nav-config nicknames and falls back to the HOUSE GROUP NAME, which is a name in code, not another
// tenant's words. A tenant whose business type hides a module (`core.tenant_vertical.nav_hidden`,
// §CORE-06.5) simply has no tile for it, because the gate already removed its pages.
import { useMemo } from 'react'
import { NAV, applyNavLayout, groupIcon, isReportCategoryGroup } from '@/lib/rbac'
import { useHubGate } from '@/lib/hub-gate'
import { moduleDoor, type LandingModule } from '@/lib/landing-tiles'

/** This viewer's modules, in their own menu order, each with the pages they may open.
 *  Safe to call anywhere under the platform layout; returns [] while the gate is still resolving. */
export function useViewerModules(): LandingModule[] {
  const { groupOK, gateItems, canOpen, navCfg } = useHubGate()
  const labels = navCfg?.labels
  const layout = navCfg?.layout

  return useMemo(() => {
    // The SAME chain the sidebar renders: the gate per item, then the tenant's own /admin/menu
    // arrangement on top (so a module a tenant renamed, reordered or emptied reads the same here as
    // it does in the menu beside it).
    const gated = NAV.filter(groupOK).map(g => ({ ...g, items: gateItems(g.items) }))
    const arranged = applyNavLayout(gated, layout)
    const label = (key: string, fallback: string) => labels?.[key] || fallback
    const out: LandingModule[] = []
    for (const g of arranged) {
      // The report-directory categories are the same pages a second time (see rbac's one home), and
      // one card per module is the whole point of this page.
      if (isReportCategoryGroup(g.group)) continue
      out.push({
        group: g.group,
        label: label('group:' + g.group, g.group),
        icon: g.icon || groupIcon(g.group),
        // The module's own dashboard, read off the group's DECLARED items (§CORE-06.5's one home)
        // and admitted only if this viewer may open it.
        door: moduleDoor(NAV.find(n => n.group === g.group)?.items, canOpen),
        items: g.items.map(it => ({ href: it.href, label: label(it.href, it.label), icon: it.icon })),
      })
    }
    return out
  }, [groupOK, gateItems, canOpen, labels, layout])
}
