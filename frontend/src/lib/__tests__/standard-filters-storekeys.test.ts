import { describe, it, expect } from 'vitest'
import { emptyStandardFilter, matchesStandardFilter, filterRows } from '../standard-filters'

type Row = { store: string; amount: number }
const ROWS: Row[] = [
  { store: 'B-60TH', amount: 10 },          // the carrier code spelling
  { store: '1 S 60th street', amount: 20 }, // the statements' spelling
  { store: '2612 Nostrand Ave', amount: 30 },
]
const acc = { store: (r: Row) => r.store }

describe('storeKeys — the resolved spellings of the store that was ticked', () => {
  it('B1 WITHOUT the resolution, ticking the roster label returns nothing (the defect)', () => {
    const sel = { ...emptyStandardFilter(), stores: ['1 S 60th St, Philadelphia'] }
    expect(filterRows(ROWS, sel, acc)).toEqual([])
  })

  it('B2 WITH it, every spelling of that one store matches', () => {
    const sel = {
      ...emptyStandardFilter(),
      stores: ['1 S 60th St, Philadelphia'],
      storeKeys: ['1 S 60th St, Philadelphia', '1 S 60th street', 'B-60TH'],
    }
    expect(filterRows(ROWS, sel, acc).map(r => r.amount)).toEqual([10, 20])
  })

  it('B3 the resolution NARROWS: another store is still out', () => {
    const sel = {
      ...emptyStandardFilter(), stores: ['1 S 60th St, Philadelphia'],
      storeKeys: ['1 S 60th St, Philadelphia', 'B-60TH'],
    }
    expect(filterRows(ROWS, sel, acc).some(r => r.store === '2612 Nostrand Ave')).toBe(false)
  })

  it('B4 an EMPTY storeKeys with stores picked means nothing was resolved, never "no filter"', () => {
    const sel = { ...emptyStandardFilter(), stores: ['Closed store'], storeKeys: [] }
    expect(filterRows(ROWS, sel, acc)).toEqual([])
  })

  it('B5 no store pick at all narrows nothing, with or without the field', () => {
    expect(filterRows(ROWS, emptyStandardFilter(), acc)).toHaveLength(3)
    expect(filterRows(ROWS, { ...emptyStandardFilter(), storeKeys: [] }, acc)).toHaveLength(3)
  })

  it('B6 case and punctuation never decide', () => {
    const sel = { ...emptyStandardFilter(), stores: ['x'], storeKeys: ['b - 60th'] }
    expect(matchesStandardFilter(ROWS[0], sel, acc)).toBe(true)
  })
})
