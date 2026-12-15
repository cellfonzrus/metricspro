import { describe, it, expect } from 'vitest'
import { storePickKeys, type StoreOptionRow } from '../store-market'

// EVERY SPELLING OF THE STORE THE READER TICKED.
// The truth table is the live house roster of 2026-12-14: one physical store arriving as an address
// (`storeops.stores`), a carrier code (`commcalc.store_mapping`) and a second address spelling.
const OPTIONS: StoreOptionRow[] = [
  { store: '1 S 60th St, Philadelphia', also_known_as: ['1 S 60th street', 'B-60TH'] },
  { store: '2612 Nostrand Ave', also_known_as: ['B-2612'] },
  { store: 'Utica Ave', also_known_as: [] },
]

describe('storePickKeys', () => {
  it('A1 nothing picked is NOT a spelling list', () => {
    expect(storePickKeys([], OPTIONS)).toEqual([])
    expect(storePickKeys(undefined, OPTIONS)).toEqual([])
  })

  it('A2 a picked store carries its code and its other address', () => {
    const keys = storePickKeys(['1 S 60th St, Philadelphia'], OPTIONS)
    expect(keys).toContain('1 S 60th St, Philadelphia')
    expect(keys).toContain('1 S 60th street')
    expect(keys).toContain('B-60TH')
    expect(keys).not.toContain('B-2612')
  })

  it('A3 binds through ANY spelling, not just the option label', () => {
    expect(storePickKeys(['b-2612'], OPTIONS).map(k => k.toUpperCase()))
      .toEqual(expect.arrayContaining(['2612 NOSTRAND AVE', 'B-2612']))
  })

  it('A4 punctuation and case never decide: "B - 2612" is the same store', () => {
    expect(storePickKeys(['B - 2612'], OPTIONS)).toContain('2612 Nostrand Ave')
  })

  it('A5 a spelling no option binds SURVIVES VERBATIM (nothing becomes unfilterable)', () => {
    expect(storePickKeys(['A store nobody declared'], OPTIONS)).toEqual(['A store nobody declared'])
  })

  it('A6 an empty option roster identifies nothing and says so by echoing the pick', () => {
    expect(storePickKeys(['Utica Ave'], [])).toEqual(['Utica Ave'])
    expect(storePickKeys(['Utica Ave'], null)).toEqual(['Utica Ave'])
  })

  it('A7 two picks of ONE store do not duplicate its spellings', () => {
    const keys = storePickKeys(['B-60TH', '1 S 60th street'], OPTIONS)
    const squashed = keys.map(k => k.toUpperCase().replace(/[^A-Z0-9]/g, ''))
    expect(new Set(squashed).size).toBe(squashed.length)
    expect(squashed.length).toBe(3)
  })

  it('A8 blank spellings are never keys', () => {
    expect(storePickKeys(['', '   '], OPTIONS)).toEqual([])
    expect(storePickKeys(['Utica Ave'], [{ store: 'Utica Ave', also_known_as: ['', null] }]))
      .toEqual(['Utica Ave'])
  })

  it('A9 reads a `label`/`id`-shaped option too (the bar hands both shapes around)', () => {
    expect(storePickKeys(['X'], [{ label: 'X', also_known_as: ['X-CODE'] }])).toContain('X-CODE')
    expect(storePickKeys(['Y'], [{ id: 'Y', also_known_as: ['Y-CODE'] }])).toContain('Y-CODE')
  })
})
