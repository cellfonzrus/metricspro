/** A table renders the SHAPE THE SERVER DECLARED — heading, field and meaning together.
 *
 *  Owner report 2026-11-29: an inventory-aging row showed five cells under six headings, so every
 *  number after `Devices` sat one column to the left. The cause was three copies of one table's
 *  shape; the fix is `item_columns`, served on the pack, rendered here. These assert the renderer
 *  the screen now uses, so a column cannot quietly go missing again.
 */
import { describe, expect, it } from 'vitest'
import { columnText, columnValue, type ItemColumn } from '@/lib/weekly-review-export'

const AGING: ItemColumn[] = [
  { heading: 'Carrier', field: 'label', kind: 'text' },
  { heading: 'Sell within', field: 'sell_within_days', kind: 'days' },
  { heading: 'Devices', field: 'devices', kind: 'count' },
  { heading: 'Within the window', field: 'within_window', kind: 'count' },
  { heading: 'Past the window', field: 'missed', kind: 'count' },
  { heading: 'Owed', field: 'owed', kind: 'money' },
]

/** The owner's own row, with the figure the fold now serves for the column that was missing. */
const ROW = { label: 'Shape One', sell_within_days: 60, devices: 1704, within_window: 863,
              missed: 841, owed: 196251.05 }

describe('an item table renders the declared shape', () => {
  it('gives every heading a cell', () => {
    expect(AGING.map(c => columnText(ROW, c)).length).toBe(AGING.length)
  })

  it('puts each figure under its own heading', () => {
    expect(AGING.map(c => columnText(ROW, c))).toEqual(
      ['Shape One', '60 days', '1704', '863', '841', '$196,251.05'])
  })

  it('states the days as days, so a window is not read as a count', () => {
    expect(columnText(ROW, AGING[1])).toBe('60 days')
  })

  it('shows an em dash for an absent figure and never a zero', () => {
    expect(columnText({ ...ROW, within_window: null }, AGING[3])).toBe('—')
    expect(columnText({ ...ROW, owed: null }, AGING[5])).toBe('—')
  })

  it('shows the declared word where a NULL means nobody set a target', () => {
    const gap: ItemColumn = { heading: 'Gap', field: 'gap', kind: 'money',
                              null_text: 'no target saved' }
    expect(columnText({ gap: null }, gap)).toBe('no target saved')
    expect(columnText({ gap: -25 }, gap)).toBe('-$25.00')
  })

  it('reads the declared fallback field when the first is blank', () => {
    const store: ItemColumn = { heading: 'Store', field: 'address', kind: 'text',
                                fallback: 'store_code' }
    expect(columnText({ address: '', store_code: 'S-1' }, store)).toBe('S-1')
    expect(columnText({ address: '1 Main St', store_code: 'S-1' }, store)).toBe('1 Main St')
  })

  it('sorts on the raw figure, not the formatted cell', () => {
    // "$1,000" sorts before "$9" as text. The comparison must be the number.
    expect(columnValue({ owed: 1000 }, AGING[5])).toBe(1000)
    expect(columnValue({ label: 'Shape One' }, AGING[0])).toBe('Shape One')
  })
})
