// WHICH MODULES AND SUBMODULES DOES A TENANT OF THIS TYPE GET? (index §CORE-65)
//
// Owner 2026-12-03: *"add all modules and sthier submodules in tenant gates for super admin to choose
// which ones to allow which tenant by the type of tenant not by the name of the tenant ... it will be
// very simliar to our roles module but for the tenants type rather than the emplioyees"*.
//
// THE CLASS this file pins. That question was answered at TWO GRAINS that never met:
//   · the module grain — `core.module_catalog.applies_to_vertical` (core/verticals.module_applies)
//   · the page grain  — `core.tenant_vertical.nav_hidden` (core/verticals.href_hidden)
// The gates fold both. The super admin's EDITOR folded neither: it rendered a page's tick from the
// page grain alone, so every page of a module the type excludes read as SHOWN while the sidebar
// hid it — measured on the live rows 2026-12-03: 10 pages on `ups_store` (vip, marketing) and 5 on
// `wireless_retail` (franchise_ops, royalty). One question, two answers, and the screen a human
// makes the decision on held the wrong one.
//
// So this module is the ONE answer, and both surfaces (Tenant Gates → By tenant type, Business
// Types) render it rather than deriving their own. It declares no module key, no page and no
// business type: the modules come from NAV via `grantableModules`, the pages from NAV, the module
// registry and its key aliases from the backend payload, and the hidden-matching rule is
// `hrefHiddenByVertical` itself — dereferenced, never restated.
import { describe, it, expect } from 'vitest'
import {
  moduleTree, moduleOn, submoduleState, togglePage, strandedBy, typeSummary,
  REASON_MODULE_OFF, REASON_PAGE_HIDDEN, REASON_ON, REASON_NO_REGISTRY, REASON_NOT_IN_REGISTRY, assignedFromMe,
} from '@/lib/tenant-type-surface'
import { grantableModules, TENANT_NAV, hrefHiddenByVertical } from '@/lib/rbac'

// Two business types, named NEUTRALLY: a real vertical key may appear only in the one mirror
// (harness_tenant_vertical §F1, RULE TWO), and the rules under test do not care which key it is —
// that is the point of them. TYPE_B stands for the type that excludes the modules in `scopes`.
const TYPE_A = 'type_a'
const TYPE_B = 'type_b'

// The live registry shape as measured 2026-12-03 (19 rows; `accounts` is spelled `account` there and
// `pos` has no row at all). Passed IN, never defaulted — see §REQUIRED below. The NAV key -> registry
// key mapping is NOT restated here: `moduleTree` dereferences `rbac.MODULE_ALIASES`, the one home the
// nav gate already asks (`moduleHiddenByVertical`).
const CATALOG = ['account', 'ai_assistant', 'asset', 'closing', 'commissions', 'crm', 'franchise_ops',
  'helpdesk', 'hr', 'marketing', 'notify', 'referral', 'royalty', 'storeops', 'supply_ordering',
  'support', 'targets', 'vip', 'vision']

describe('§REQUIRED — the module registry is an argument, never a house default', () => {
  it('identifies nothing when nothing is declared, and says so', () => {
    const tree = moduleTree([])
    expect(tree.length).toBeGreaterThan(0)              // the modules still LIST
    expect(tree.every(m => !m.assignable)).toBe(true)    // but none can be assigned
    expect(tree.every(m => m.why === REASON_NO_REGISTRY)).toBe(true)
  })

  it('takes the registry positionally and has no default parameter for it', () => {
    // A caller that has not asked the platform must not be able to answer (CLAUDE.md 2026-10-30).
    expect(() => (moduleTree as unknown as () => unknown)()).toThrow()
  })
})

describe('§TREE — every module NAV gates on, with its own pages and nothing retyped', () => {
  const tree = moduleTree(CATALOG)

  it('lists exactly the modules grantableModules does, in that order', () => {
    expect(tree.map(m => m.key)).toEqual(grantableModules().map(m => m.key))
  })

  it('gives every module its NAV pages, each page under exactly one module', () => {
    const seen = new Set<string>()
    for (const m of tree) for (const s of m.submodules) {
      expect(seen.has(s.href)).toBe(false)
      seen.add(s.href)
    }
    const navHrefs = new Set<string>()
    for (const g of TENANT_NAV) for (const it of g.items) navHrefs.add(it.href)
    expect(seen).toEqual(navHrefs)
  })

  it('marks a module with no registry row unassignable, naming it', () => {
    const pos = tree.find(m => m.key === 'pos')!
    expect(pos.assignable).toBe(false)
    // The reason is BUSINESS words, never a table name — §19.38's infra-names lock scans rendered
    // copy, and this string is rendered. It must still SAY which fact is missing.
    expect(pos.why).toBe(REASON_NOT_IN_REGISTRY)
    expect(pos.why).toMatch(/module registry/)
    expect(pos.why).not.toMatch(/[a-z]+\.[a-z_]+/)
    expect(pos.submodules.length).toBeGreaterThan(0)   // its pages are still SHOWN, not dropped
  })

  it('resolves an aliased NAV key to its registry row rather than calling it missing', () => {
    const accounts = tree.find(m => m.key === 'accounts')!
    expect(accounts.assignable).toBe(true)
    expect(accounts.registry_key).toBe('account')
  })
})

describe('§FOLD — a page state answers BOTH grains (the measured defect)', () => {
  const scopes = { vip: [TYPE_A], marketing: [TYPE_A], franchise_ops: [TYPE_B], royalty: [TYPE_B] }

  it('a module excluded from the type switches its pages off even when nav_hidden is silent', () => {
    const page = '/commcalc/vip'
    expect(hrefHiddenByVertical(page, [])).toBe(false)           // the page grain alone says SHOWN
    const st = submoduleState(page, 'vip', TYPE_B, scopes, [])
    expect(st.on).toBe(false)                                     // the fold says HIDDEN
    expect(st.reason).toBe(REASON_MODULE_OFF)
  })

  it('a page hidden by the type is off even when its module is on', () => {
    const st = submoduleState('/commcalc/gp', 'commissions', TYPE_B, scopes, ['/commcalc/gp'])
    expect(st.on).toBe(false)
    expect(st.reason).toBe(REASON_PAGE_HIDDEN)
  })

  it('both grains clear means on', () => {
    expect(submoduleState('/commcalc/gp', 'commissions', TYPE_A, scopes, []))
      .toEqual({ on: true, reason: REASON_ON })
  })

  it('moduleOn: an empty scope is every type, a listed scope only that type', () => {
    expect(moduleOn('commissions', TYPE_B, scopes)).toBe(true)
    expect(moduleOn('vip', TYPE_B, scopes)).toBe(false)
    expect(moduleOn('vip', TYPE_A, scopes)).toBe(true)
  })
})

describe('§TENANT-ISOLATION — one type never answers for another', () => {
  const scopes = { vip: [TYPE_A] }
  it('a hide written for one type leaves the other untouched, both ways', () => {
    const hidden = togglePage([], '/commcalc/gp', true)
    expect(submoduleState('/commcalc/gp', 'commissions', TYPE_B, scopes, hidden).on).toBe(false)
    expect(submoduleState('/commcalc/gp', 'commissions', TYPE_A, scopes, []).on).toBe(true)
    expect(submoduleState('/commcalc/vip', 'vip', TYPE_A, scopes, []).on).toBe(true)
    expect(submoduleState('/commcalc/vip', 'vip', TYPE_B, scopes, []).on).toBe(false)
  })
})

describe('§WRITE — a page tick writes an EXACT entry and moves nothing else', () => {
  it('hides with href$ so no child page is swept (the §CORE-06.5 over-reach)', () => {
    const next = togglePage([], '/commcalc/targets', true)
    expect(next).toContain('/commcalc/targets$')
    expect(hrefHiddenByVertical('/commcalc/targets', next)).toBe(true)
    expect(hrefHiddenByVertical('/commcalc/targets/settings', next)).toBe(false)
  })

  it('is idempotent and reversible', () => {
    const on = togglePage(togglePage([], '/commcalc/gp', true), '/commcalc/gp', true)
    expect(on.filter(h => h.startsWith('/commcalc/gp')).length).toBe(1)
    expect(togglePage(on, '/commcalc/gp', false)).toEqual([])
  })

  it('un-hiding a page covered by a subtree entry changes no other page', () => {
    const before = ['/commcalc/targets']           // a bare entry: targets AND everything under it
    const after = togglePage(before, '/commcalc/targets', false)
    expect(hrefHiddenByVertical('/commcalc/targets', after)).toBe(false)
    for (const g of TENANT_NAV) for (const it of g.items) {
      if (it.href === '/commcalc/targets') continue
      expect(hrefHiddenByVertical(it.href, after)).toBe(hrefHiddenByVertical(it.href, before))
    }
  })
})

describe('§STRAND — a tick that leaves a page with no door is reported (§CORE-06.5)', () => {
  it('reports the pages a hidden hub would strand', () => {
    const hub = TENANT_NAV.find(g => g.items.some(i => i.href.startsWith('/hub/')))!
    const hubItem = hub.items.find(i => i.href.startsWith('/hub/'))!
    const stranded = strandedBy([hubItem.href + '$'])
    expect(Array.isArray(stranded)).toBe(true)
    for (const s of stranded) expect(s.href).not.toBe(hubItem.href)
  })

  it('reports nothing when nothing is hidden', () => {
    expect(strandedBy([])).toEqual([])
  })
})

describe('§SUMMARY — the counts a surface prints are folded here, never counted again', () => {
  it('counts modules and submodules on for a type', () => {
    const s = typeSummary(moduleTree(CATALOG), TYPE_B, { vip: [TYPE_A] }, [])
    expect(s.modules_on + s.modules_off).toBe(grantableModules().length)
    expect(s.submodules_on).toBeGreaterThan(0)
    expect(s.submodules_on + s.submodules_off).toBe(s.submodules_total)
  })
})

describe('§WIZARD — the tenant’s own step answers from the payload it already has', () => {
  it('counts what the type assigns, folding the module grain the backend already folded', () => {
    const all = assignedFromMe([], [])
    expect(all.modules_on).toBe(all.modules_total)
    expect(all.submodules_on).toBe(all.submodules_total)

    const some = assignedFromMe(['vip'], ['/commcalc/gp$'])
    expect(some.modules_on).toBe(all.modules_total - 1)
    expect(some.modules.find(m => m.key === 'vip')!.on).toBe(false)
    expect(some.submodules_on).toBeLessThan(all.submodules_on)
  })

  it('treats the registry spelling and the nav spelling of a module as one module', () => {
    // The backend withholds `account`; the nav gates on `accounts`. One module, not two.
    const a = assignedFromMe(['account'], [])
    expect(a.modules.find(m => m.key === 'accounts')!.on).toBe(false)
  })

  it('an absent hidden list means nothing was withheld, which is a real answer', () => {
    const none = assignedFromMe(undefined, undefined)
    expect(none.modules_on).toBe(none.modules_total)
    expect(none.submodules_on).toBe(none.submodules_total)
  })
})
