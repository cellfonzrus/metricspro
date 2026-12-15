import { describe, it, expect } from 'vitest'
import { emptyStandardFilter } from '../standard-filters'
import { applyManagerPick, type ManagerOption } from '../manager-filter'

const MGRS: ManagerOption[] = [
  { id: 'E007', label: 'Ismail', stores: ['B-60TH', '1 S 60th street'], reps: ['ALI'], markets: ['NYC'] },
]

describe('a manager pick never inherits an earlier store pick’s resolved spellings', () => {
  it('C1 picking a manager REPLACES storeKeys with that manager’s own stores', () => {
    const prev = { ...emptyStandardFilter(), stores: ['2612 Nostrand Ave'], storeKeys: ['B-2612', '2612 Nostrand Ave'] }
    const next = applyManagerPick(prev, MGRS, ['E007'])
    expect([...(next.stores || [])].sort()).toEqual(['1 S 60th street', 'B-60TH'])
    expect(next.storeKeys).toEqual(next.stores)
    expect(next.storeKeys).not.toContain('B-2612')
  })

  it('C2 clearing the manager clears the resolved spellings too', () => {
    const prev = { ...emptyStandardFilter(), managers: ['E007'], stores: ['B-60TH'], storeKeys: ['B-60TH'] }
    const next = applyManagerPick(prev, MGRS, [])
    expect(next.stores).toEqual([])
    expect(next.storeKeys).toEqual([])
  })

  it('C3 a store the reader had already picked and the manager covers is KEPT, and resolved to it', () => {
    const prev = { ...emptyStandardFilter(), stores: ['B-60TH'], storeKeys: ['B-60TH', 'nonsense'] }
    const next = applyManagerPick(prev, MGRS, ['E007'])
    expect(next.stores).toEqual(['B-60TH'])
    expect(next.storeKeys).toEqual(['B-60TH'])
  })
})
