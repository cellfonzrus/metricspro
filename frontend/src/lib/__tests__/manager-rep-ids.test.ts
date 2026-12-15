import { describe, it, expect } from 'vitest'
import { emptyStandardFilter, filterRows } from '../standard-filters'
import { applyManagerPick, managerReach, type ManagerOption } from '../manager-filter'

const MGRS: ManagerOption[] = [
  { id: 'E007', label: 'Ismail', stores: ['B-60TH'], reps: ['Ali Khan', 'ALI K'], rep_ids: ['E101', 'E102'], markets: ['NYC'] },
]

describe('a report keyed on employee_id is matched too', () => {
  it('D1 the reach carries the ids beside the names', () => {
    const r = managerReach(MGRS, ['E007'])
    expect(r.reps).toEqual(expect.arrayContaining(['Ali Khan', 'ALI K']))
    expect(r.repIds).toEqual(['E101', 'E102'])
  })

  it('D2 the pick resolves into repKeys: names AND ids', () => {
    const v = applyManagerPick(emptyStandardFilter(), MGRS, ['E007'])
    expect(v.repKeys).toEqual(expect.arrayContaining(['Ali Khan', 'ALI K', 'E101', 'E102']))
    expect(v.reps).toEqual(['ALI K', 'Ali Khan'])
  })

  it('D3 rows keyed on the ID match, and a stranger does not', () => {
    const rows = [{ employee_id: 'E101' }, { employee_id: 'E999' }]
    const v = applyManagerPick(emptyStandardFilter(), MGRS, ['E007'])
    expect(filterRows(rows, v, { rep: r => r.employee_id })).toEqual([{ employee_id: 'E101' }])
  })

  it('D4 rows keyed on the NAME still match (nothing was taken away)', () => {
    const rows = [{ rep: 'Ali Khan' }, { rep: 'Someone Else' }]
    const v = applyManagerPick(emptyStandardFilter(), MGRS, ['E007'])
    expect(filterRows(rows, v, { rep: r => r.rep })).toEqual([{ rep: 'Ali Khan' }])
  })

  it('D5 clearing the manager clears the resolved rep keys', () => {
    const v = applyManagerPick(emptyStandardFilter(), MGRS, [])
    expect(v.repKeys).toEqual([])
  })

  it('D6 a plain rep pick is unaffected: no repKeys, compare the pick itself', () => {
    const sel = { ...emptyStandardFilter(), reps: ['Ali Khan'] }
    expect(filterRows([{ rep: 'ali khan' }], sel, { rep: r => r.rep })).toHaveLength(1)
    expect(sel.repKeys).toBeUndefined()
  })
})
