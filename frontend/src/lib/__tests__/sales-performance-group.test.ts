// SALES & PERFORMANCE IS ITS OWN SIDEBAR GROUP (index §CORE-98, owner directive 2026-12-17).
//
// Owner: *"move sales and performance to its own tab on the side bar out of the icnentives"*.
//
// THE INSTANCE: "Sales & Performance" existed only as a TILE inside the Incentives hub's designed
// layout (mig 947's house `tiles`/`incentives` row) — thirteen sales-reporting pages whose NAV rows
// all sat in the Incentives group and were every one of them `tileOnly`, so the sidebar showed them
// nowhere else. Sales reporting is not an incentive, and the only door to it was two clicks inside a
// dashboard about pay.
//
// THE CLASS: "which sidebar group does a page belong to" must have ONE answer — the page's own
// `rbac.NAV` row (§CORE-58's rule for workflows, applied to a whole section). Moving the thirteen
// rows out of Incentives into a group of their own is therefore the WHOLE fix: the sidebar, the
// /home landing tiles, ⌘K, the Reports directory and /hub/[group] all dereference that one row, so
// none of them can disagree. The house tile layout (mig 1169) follows the declaration; it does not
// define it.
//
// RBAC IS UNCHANGED BY A MOVE. Every moved row keeps its `module` and its `scopes` byte-for-byte —
// pinned below href by href — so no viewer gains or loses a page. The cross-vertical sweep that
// proves no business type is left with a dead tab is backend/harness_nav_reachability.py §G.
import { describe, it, expect } from 'vitest'
import { TENANT_NAV as NAV, type NavItem } from '@/lib/rbac'
import { groupHubItem, slugGroup } from '@/lib/tile-hubs'

const GROUP = 'Sales & Performance'
const HUB = '/hub/sales-performance'
const INCENTIVES = 'Incentives'

// The thirteen pages the mig-947 "Sales & Performance" tile named, with the scopes their Incentives
// rows carried before the move. `undefined` = unrestricted (no `scopes` key at all).
const MOVED: Record<string, string[] | undefined> = {
  '/commcalc': undefined,
  '/commcalc/sales-report': undefined,
  '/commcalc/sales-comparison': undefined,
  '/commcalc/custom-report': undefined,
  '/commcalc/exec': ['all', 'market'],
  '/commcalc/exec/mtd': ['all', 'market'],
  '/commcalc/activations': ['all', 'market'],
  '/commcalc/kpi': undefined,
  '/commcalc/device-history': undefined,
  '/commcalc/productivity': ['all', 'market'],
  '/commcalc/productivity-insights': ['all', 'market'],
  '/commcalc/sales-analyzer': ['all', 'market', 'store'],
  '/commcalc/whatif': ['all', 'market'],
}

const group = () => NAV.find(g => g.group === GROUP)
const items = (name: string): NavItem[] => NAV.find(g => g.group === name)?.items ?? []

describe('the group exists and is a proper converted group', () => {
  it('is declared, with the commissions module', () => {
    const g = group()
    expect(g).toBeTruthy()
    expect(g!.module).toBe('commissions')
    expect(g!.icon).toBeTruthy()
  })

  it('declares exactly one hub, and it is the slug /hub/[group] resolves', () => {
    const g = group()!
    const hubs = g.items.filter(i => i.href.startsWith('/hub/'))
    expect(hubs.length).toBe(1)
    expect(hubs[0].href).toBe(HUB)
    expect(HUB).toBe('/hub/' + slugGroup(GROUP))
    expect(groupHubItem(g.items)?.href).toBe(HUB)
    expect(hubs[0].tileOnly).toBeUndefined()   // the hub is the one row the sidebar renders
  })

  it('every page row is tileOnly — the hub covers them', () => {
    for (const it of group()!.items) {
      if (it.href === HUB) continue
      expect(it.tileOnly, it.href).toBe(true)
    }
  })
})

describe('the thirteen pages moved, and nothing else did', () => {
  it('each one is in Sales & Performance', () => {
    const hrefs = group()!.items.map(i => i.href)
    for (const href of Object.keys(MOVED)) expect(hrefs, href).toContain(href)
  })

  it('and no longer in Incentives', () => {
    const hrefs = items(INCENTIVES).map(i => i.href)
    for (const href of Object.keys(MOVED)) expect(hrefs, href).not.toContain(href)
  })

  it('Incentives keeps everything else it had', () => {
    const hrefs = items(INCENTIVES).map(i => i.href)
    for (const href of ['/hub/incentives', '/commcalc/reports', '/commcalc/ma-commission',
                        '/commcalc/pay-simulator', '/commcalc/comp-trend', '/commcalc/flags',
                        '/commcalc/commission-discrepancy']) {
      expect(hrefs, href).toContain(href)
    }
  })

  it('RBAC is byte-identical: every moved row keeps its module and scopes', () => {
    const g = group()!
    for (const [href, scopes] of Object.entries(MOVED)) {
      const row = g.items.find(i => i.href === href)!
      expect(row.module, href).toBe('commissions')
      expect(row.scopes, href).toEqual(scopes)
    }
  })

  it('no page is listed twice inside the new group', () => {
    const hrefs = group()!.items.map(i => i.href)
    expect(new Set(hrefs).size).toBe(hrefs.length)
  })
})
