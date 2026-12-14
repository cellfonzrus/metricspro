// A PAGE'S NAME HAS ONE HOME, AND NO TWO ROWS OF A GROUP MAY CARRY IT (index §CORE-82).
//
// OWNER DIRECTIVE 2026-12-14: *"Change the name store takeover module to finance as that is mis
// represented"*. The report it names is not a module — it is one row of the **Finance** group, which
// already carries a row called "Finance Dashboard", so the literal word "Finance" would have made the
// menu, the ⌘K list and the Reports directory answer one name with two destinations.
//
// THE CLASS, not the instance: a renameable name that is typed twice drifts. `rbac.NAV` is the one
// home (`navLabelForPath` has derived every browser tab title from it since 2026-09-27), and this
// page's own <h1> held a SECOND spelling of the same words — rename the nav row and the heading would
// have kept the old name on the screen. `navEntryForPath` is that one home widened to the icon, so a
// heading can dereference both rather than re-spell either.
//
// Nothing here reads a tenant's own vocabulary: a nav label is house copy, identical for every
// tenant, and this change moves no href, module or scope, so no tenant gains or loses a page.
import { describe, it, expect } from 'vitest'
// TENANT_NAV, not bare NAV: the platform-only groups are the super admin's own (index §38) and a
// consumer that walks NAV without asking platformOK fails harness_super_admin_toolbox §E1. The sweep
// that DOES cover every group, the toolbox's included, is backend/harness_nav_label_one_home.py §B,
// which parses rbac.ts rather than importing it.
import { TENANT_NAV as NAV, navEntryForPath, navLabelForPath, isDeepLinkItem } from '@/lib/rbac'

const TAKEOVER = '/commcalc/store-takeover'

describe('the renamed report', () => {
  it('is named for the finance work it does, not for a takeover', () => {
    expect(navLabelForPath(TAKEOVER)).toBe('Store Financial Evaluation')
  })

  it('still lives in the Finance group, with its href, module and scope untouched', () => {
    const group = NAV.find(g => g.items.some(i => i.href === TAKEOVER))
    expect(group?.group).toBe('Finance')
    const item = group?.items.find(i => i.href === TAKEOVER)
    expect(item?.module).toBe('commissions')
    expect(item?.scopes).toEqual(['all'])
  })
})

describe('navEntryForPath — the one home for what a page is called and shown as', () => {
  it('returns the label AND the icon of the row, so a heading re-spells neither', () => {
    const e = navEntryForPath(TAKEOVER)
    expect(e?.label).toBe('Store Financial Evaluation')
    expect(e?.icon).toBe('🏷️')
  })

  // Every row EXCEPT a deep link (`/commcalc/productivity?tab=ranking`), whose query string is
  // stripped on purpose so it resolves to the page it deep-links into — that is the title derivation's
  // documented behaviour, not a disagreement.
  it('agrees with navLabelForPath on every row of the registry', () => {
    const counts = new Map<string, number>()
    for (const g of NAV) for (const it of g.items) counts.set(it.href, (counts.get(it.href) || 0) + 1)
    for (const g of NAV) for (const it of g.items) {
      expect(navLabelForPath(it.href)).toBe(navEntryForPath(it.href)?.label)
      if (isDeepLinkItem(it) || (counts.get(it.href) || 0) > 1) continue
      expect(navEntryForPath(it.href)?.label).toBe(it.label)
    }
  })

  it('keeps the longest-prefix match of the title derivation', () => {
    expect(navEntryForPath(TAKEOVER + '/anything?x=1')?.label).toBe('Store Financial Evaluation')
  })

  it('answers null for a path the registry does not name', () => {
    expect(navEntryForPath('/nowhere-at-all')).toBeNull()
  })
})

describe('no two rows of one group answer to the same name', () => {
  it('holds for every group', () => {
    for (const g of NAV) {
      const seen = new Map<string, string>()
      for (const it of g.items) {
        expect(seen.has(it.label), `${g.group} names both ${seen.get(it.label)} and ${it.href} "${it.label}"`).toBe(false)
        seen.set(it.label, it.href)
      }
    }
  })

  it('would have caught the literal "Finance" this rename was asked for', () => {
    const finance = NAV.find(g => g.group === 'Finance')!
    const labels = finance.items.map(i => i.label)
    expect(labels).not.toContain('Finance')      // the group's own name
    expect(labels).toContain('Finance Dashboard')  // the row that already holds the word
  })
})
