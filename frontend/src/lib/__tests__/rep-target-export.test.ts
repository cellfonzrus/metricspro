// THE REP-TARGET EXPORT LAYS OUT THE SERVER'S OWN FIGURES AND ADDS UP NOTHING (§COMMCALC-92).
//
// The arithmetic is proved DB-free in `backend/harness_rep_target_breakdown.py` and through the
// endpoint in `tests/integration/test_rep_target_scopes_export.py`. What is only testable here is
// the layout contract: that the sheet prints the baseline the server named, that a person whose
// share could not be measured gets a BLANK cell and the reason beside it, that a scope which does
// not foot says so rather than looking complete, and that the category columns are the TENANT'S own.

import { describe, it, expect } from 'vitest'
import {
  repTargetRows, repTargetColumns, repTargetSubtitle, REP_EXPORT_SCOPES,
  type RepTargetBlock, type RepTargetScopes, type ScopeRollup, type AxisCat,
  type RepSheetRow,
} from '@/lib/rep-target-export'
import type { ExportColumn } from '@/lib/export'

const CATS: AxisCat[] = [
  { key: 'activations', label: 'Activations', unit: 'count' },
  { key: 'accessories', label: 'Accessories $', unit: 'dollars' },
]
// A tenant that declared its OWN category, to prove nothing is keyed off house words.
const TABLET_CATS: AxisCat[] = [{ key: 'tablets', label: 'Tablets', unit: 'count' }]

const REP = (rep: string, share: number | null, hours: number | null,
             targets: Record<string, number | null>, reason = '') =>
  ({ rep, share, basis: share == null ? 'not_measured_no_person_hours' : 'measured',
     reason, scheduled_hours: hours, targets })

const B1: RepTargetBlock = {
  store_code: 'S1', label: 'North Ave', market: 'Chicago', has_target_row: true,
  baseline: { activations: 100, accessories: 8000 },
  reps: [
    REP('Kellie Mark', 0.9586466, 255, { activations: 96, accessories: 7669.17 }),
    REP('Ariful Islam Khan', 0.0413534, 11, { activations: 4, accessories: 330.83 }),
    REP('Never Scheduled', null, null, { activations: null, accessories: null },
        'This person has no shift on the published schedule for this period.'),
  ],
  apportioned: { activations: 100, accessories: 8000 },
  unapportioned: { activations: 0, accessories: 0 },
  share_total: 1, unmeasured: [{ person: 'Never Scheduled', reason: 'no published hours' }],
  foots: true,
}
const B2: RepTargetBlock = {
  store_code: 'S2', label: 'Grand', market: 'North', has_target_row: true,
  baseline: { activations: 50, accessories: 5000 },
  reps: [REP('Lone Rep', null, null, { activations: null, accessories: null }, 'no shifts published')],
  apportioned: { activations: 0, accessories: 0 },
  unapportioned: { activations: 50, accessories: 5000 },
  share_total: 0, unmeasured: [{ person: 'Lone Rep', reason: 'no published hours' }],
  foots: false,
}

const ROLL = (scope: ScopeRollup['scope'], group: string, blocks: RepTargetBlock[],
              extra: Partial<ScopeRollup> = {}): ScopeRollup => ({
  scope, group,
  stores: blocks.map(b => b.label),
  store_count: blocks.length,
  rep_count: blocks.reduce((n, b) => n + b.reps.length, 0),
  baseline: { activations: blocks.reduce((n, b) => n + b.baseline.activations, 0),
              accessories: blocks.reduce((n, b) => n + b.baseline.accessories, 0) },
  rep_total: { activations: blocks.reduce((n, b) => n + b.apportioned.activations, 0),
               accessories: blocks.reduce((n, b) => n + b.apportioned.accessories, 0) },
  unapportioned: { activations: blocks.reduce((n, b) => n + b.unapportioned.activations, 0),
                   accessories: blocks.reduce((n, b) => n + b.unapportioned.accessories, 0) },
  unmeasured: blocks.flatMap(b => b.unmeasured.map(u => ({ ...u, store: b.label }))),
  stores_without_goal: [],
  foots: blocks.every(b => b.foots),
  ...extra,
})

const BLOCKS = [B1, B2]
const SCOPES: RepTargetScopes = {
  company: ROLL('company', 'Company', BLOCKS),
  markets: [ROLL('market', 'Chicago', [B1]), ROLL('market', 'North', [B2])],
  stores: [ROLL('store', 'North Ave', [B1]), ROLL('store', 'Grand', [B2])],
  units: { activations: 'count', accessories: 'dollars' },
  notice: [],
}

const cell = (cols: ExportColumn[], header: string, row: RepSheetRow) =>
  cols.find(c => c.header === header)!.get(row)

describe('the three scopes', () => {
  it('offers store, market and company', () => {
    expect([...REP_EXPORT_SCOPES]).toEqual(['store', 'market', 'company'])
  })

  it('prints one baseline row per group, with the people under it', () => {
    const rows = repTargetRows(BLOCKS, SCOPES, 'market', CATS)
    const groups = rows.filter(r => r.kind === 'baseline').map(r => r.group)
    expect(groups).toEqual(['Chicago', 'North'])
    const chicago = rows.filter(r => r.group === 'Chicago' && r.kind === 'rep')
    expect(chicago.map(r => r.who)).toEqual(
      ['Kellie Mark', 'Ariful Islam Khan', 'Never Scheduled'])
  })

  it('names the store a person works, which at market scope is not the group', () => {
    const rows = repTargetRows(BLOCKS, SCOPES, 'company', CATS)
    const kellie = rows.find(r => r.who === 'Kellie Mark')!
    expect(kellie.group).toBe('Company')
    expect(kellie.store).toBe('North Ave')
  })

  it('prints the baseline the SERVER named — it never re-adds the stores', () => {
    const rows = repTargetRows(BLOCKS, SCOPES, 'company', CATS)
    const baseline = rows.find(r => r.kind === 'baseline')!
    expect(baseline.values.accessories).toBe(13000)
    // and the rep rows under it are the server's own goals, unchanged
    expect(rows.find(r => r.who === 'Kellie Mark')!.values.accessories).toBe(7669.17)
  })

  it('at store scope the group is the store and there is no second store column', () => {
    const cols = repTargetColumns(CATS, 'store')
    // The scope column IS the store, so a second column of the same word would be noise.
    expect(cols.filter(c => c.header === 'Store')).toHaveLength(1)
    expect(cols[0].header).toBe('Store')
    expect(repTargetColumns(CATS, 'market').map(c => c.header)).toContain('Store')
  })
})

describe('a goal nobody could measure', () => {
  const rows = repTargetRows(BLOCKS, SCOPES, 'store', CATS)
  const cols = repTargetColumns(CATS, 'store')
  const absent = rows.find(r => r.who === 'Never Scheduled')!

  it('is BLANK, never a zero', () => {
    expect(absent.values.accessories).toBeNull()
    expect(cell(cols, 'Accessories $', absent)).toBe('')
    expect(cell(cols, 'Share of goal', absent)).toBe('')
  })

  it('carries the reason into the sheet, so an exported file still says why', () => {
    expect(cell(cols, 'Note', absent)).toMatch(/no shift on the published schedule/)
  })
})

describe('a scope whose parts do not add up says so', () => {
  const rows = repTargetRows(BLOCKS, SCOPES, 'store', CATS)

  it('names the unassigned remainder as its own row', () => {
    const gap = rows.filter(r => r.kind === 'gap')
    expect(gap).toHaveLength(1)
    expect(gap[0].group).toBe('Grand')
    expect(gap[0].values.accessories).toBe(5000)
    expect(gap[0].note).toMatch(/Lone Rep/)
  })

  it('adds no gap row to a scope that foots', () => {
    expect(rows.filter(r => r.group === 'North Ave' && r.kind === 'gap')).toHaveLength(0)
  })

  it('says it in the subtitle too, so the sheet cannot be read as complete', () => {
    expect(repTargetSubtitle(SCOPES, 'store', 'October 2026'))
      .toMatch(/1 of 2 do NOT add up/)
    expect(repTargetSubtitle({ ...SCOPES, stores: [SCOPES.stores[0]] }, 'store', 'October 2026'))
      .not.toMatch(/do NOT add up/)
  })
})

describe('the category columns are the TENANT\'S own', () => {
  it('a tenant that declared Tablets gets a Tablets column and no house ones', () => {
    const cols = repTargetColumns(TABLET_CATS, 'company').map(c => c.header)
    expect(cols).toContain('Tablets')
    expect(cols).not.toContain('Activations')
    expect(cols).not.toContain('Accessories $')
  })

  it('a tenant that declared nothing gets no category columns, never another tenant\'s', () => {
    const cols = repTargetColumns([], 'company').map(c => c.header)
    expect(cols).toEqual(['Company', 'Store', 'Who', 'Scheduled hours', 'Share of goal', 'Note'])
  })

  it('a category the payload does not carry reads blank rather than throwing', () => {
    const rows = repTargetRows(BLOCKS, SCOPES, 'store', TABLET_CATS)
    expect(rows.every(r => r.values.tablets === null)).toBe(true)
  })

  it('money columns are marked money and counts are not', () => {
    const cols = repTargetColumns(CATS, 'store')
    expect(cols.find(c => c.header === 'Accessories $')!.money).toBe(true)
    expect(cols.find(c => c.header === 'Activations')!.money).toBeFalsy()
  })
})
