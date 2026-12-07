/** MONTH REVIEW — the screen's own derivations (owner ask 2026-12-07, index §COMMCALC-103).
 *
 *  Owner, verbatim: *"i need this month over momnth pdf in the management dashboard as an on
 *  demand pdf in the same format"* and *"also need the p&l for each store for teh last 4 months"*.
 *
 *  THE RULE THESE EXIST FOR, borrowed from the Weekly Performance Review: a spreadsheet has no
 *  colour and no tooltip, and a screen cell has no room for a sentence. A half nobody could read
 *  must therefore render and EXPORT blank, never 0 — in a profit column a 0 reads as "we measured
 *  it, and the store broke even", which is the fake-zero class this platform treats as a defect.
 *  Every figure here is the server's; this file chooses nothing but how an absence is spelled.
 */
import { describe, expect, it } from 'vitest'
import {
  cellText, changeText, drillFor, drillKey, drillRefusal, monthHeading,
  monthReviewCell, monthReviewSheets, storeRows,
  type MonthReviewPack,
} from '@/lib/month-review'

const MONTHS = ['2026-09', '2026-10', '2026-11']

const PACK: MonthReviewPack = {
  company: 'Luxelink Wireless LLC',
  months: MONTHS,
  latest: '2026-11',
  previous: '2026-10',
  scope_label: 'NY',
  metrics: [
    { key: 'revenue', label: 'POS revenue', kind: 'money', source: 'sales' },
    { key: 'devices', label: 'Devices', kind: 'count', source: 'sales' },
    { key: 'activation', label: 'Activations', kind: 'count', source: 'sales' },
    { key: 'net_income', label: 'Net income', kind: 'money', source: 'pl' },
  ],
  stores: [
    {
      store_key: 'nostrand', label: 'Nostrand', store_code: 'LUX-NY-NOSTRAND', market: 'NY',
      months: {
        '2026-09': { revenue: 1000, devices: 10, activation: 4, net_income: -250,
                     pl: { net_income: -250 }, pl_reason: null, absent: null, suppressed: null },
        // OCTOBER: the classification fields were blank on most lines, so the field-dependent
        // counts are withheld. The revenue beside them is NOT withheld — it never read a field.
        '2026-10': { revenue: 1200, devices: 12, activation: null, net_income: null,
                     pl: null, pl_reason: 'the statement could not be read',
                     absent: null, suppressed: ['activation', 'byod'] },
        '2026-11': { revenue: 1500, devices: 15, activation: 6, net_income: 300,
                     pl: { net_income: 300 }, pl_reason: null, absent: null, suppressed: null },
      },
      change: {
        revenue: { current: 1500, previous: 1200, delta: 300, pct: 25 },
        devices: { current: 15, previous: 12, delta: 3, pct: 25 },
        activation: { current: 6, previous: null, delta: null, pct: null },
        net_income: { current: 300, previous: null, delta: null, pct: null },
      },
    },
    {
      // A STORE THAT OPENED IN NOVEMBER: the months before it traded are an absence with a word,
      // not a run of zeros. A zero row would read as "open, and sold nothing".
      store_key: 'graham', label: 'Graham', store_code: 'LUX-NY-GRAHAM', market: 'NY',
      months: {
        '2026-09': { revenue: null, devices: null, activation: null, net_income: null,
                     pl: null, pl_reason: 'this store carries no row in the month’s statement',
                     absent: 'not_trading', suppressed: null },
        '2026-10': { revenue: null, devices: null, activation: null, net_income: null,
                     pl: null, pl_reason: 'this store carries no row in the month’s statement',
                     absent: 'not_trading', suppressed: null },
        '2026-11': { revenue: 800, devices: 8, activation: 3, net_income: 50,
                     pl: { net_income: 50 }, pl_reason: null, absent: null, suppressed: null },
      },
      change: {
        revenue: { current: 800, previous: null, delta: null, pct: null },
        devices: { current: 8, previous: null, delta: null, pct: null },
        activation: { current: 3, previous: null, delta: null, pct: null },
        net_income: { current: 50, previous: null, delta: null, pct: null },
      },
    },
  ],
  markets: ['NY'],
  totals: {
    months: {
      '2026-09': { revenue: 1000, devices: 10, activation: 4, net_income: -250 },
      '2026-10': { revenue: 1200, devices: 12, activation: null, net_income: null },
      '2026-11': { revenue: 2300, devices: 23, activation: 9, net_income: 350 },
    },
    change: {
      revenue: { current: 2300, previous: 1200, delta: 1100, pct: 91.7 },
      devices: { current: 23, previous: 12, delta: 11, pct: 91.7 },
      activation: { current: 9, previous: null, delta: null, pct: null },
      net_income: { current: 350, previous: null, delta: null, pct: null },
    },
  },
  coverage: {
    classification: {
      '2026-09': { comparable: true, ratio: 0.34, measured: 862, lines: 2543, why: '' },
      '2026-10': { comparable: false, ratio: 0.05, measured: 133, lines: 2441,
                   why: 'the classification field is blank on 95% of October’s lines' },
      '2026-11': { comparable: true, ratio: 0.39, measured: 1321, lines: 3351, why: '' },
    },
    classification_note: 'October’s activation and BYOD counts are withheld.',
    device_vocabulary: { declared: true, departments: ['Handset'], basis: 'declared' },
    profit: {
      '2026-09': { readable: true, reason: '' },
      '2026-10': { readable: false, reason: 'the statement could not be read' },
      '2026-11': { readable: true, reason: '' },
    },
  },
}

// ── a cell says what it is, and an absence is never a zero ────────────────────────────────────────
describe('cellText', () => {
  it('spells money and counts the way the pack declared them', () => {
    expect(cellText(1500, 'money')).toBe('$1,500')
    expect(cellText(15, 'count')).toBe('15')
    expect(cellText(-250, 'money')).toBe('-$250')
  })

  it('renders a value nobody measured as an absence, NEVER as 0', () => {
    expect(cellText(null, 'money')).toBe('—')
    expect(cellText(undefined, 'count')).toBe('—')
    // the guard that matters: a real zero still reads as a zero
    expect(cellText(0, 'money')).toBe('$0')
    expect(cellText(0, 'count')).toBe('0')
  })
})

describe('changeText', () => {
  it('gives the delta and the percent when both sides were measured', () => {
    expect(changeText(PACK.stores[0].change.revenue, 'money')).toBe('+$300 (+25.0%)')
  })

  it('refuses a change when a side was not measured', () => {
    // A fall from a figure nobody measured is not a fall. The November activation count is real;
    // October's is withheld, so there is no comparison to print.
    expect(changeText(PACK.stores[0].change.activation, 'count')).toBe('—')
    expect(changeText(PACK.stores[1].change.revenue, 'money')).toBe('—')
  })
})

describe('monthHeading', () => {
  it('names the month in words', () => {
    expect(monthHeading('2026-11')).toBe('Nov 2026')
    expect(monthHeading('2026-09')).toBe('Sep 2026')
  })

  it('gives a month it cannot read back unchanged rather than inventing one', () => {
    expect(monthHeading('october')).toBe('october')
    expect(monthHeading('')).toBe('')
  })
})

// ── the rows the screen draws ─────────────────────────────────────────────────────────────────────
describe('storeRows', () => {
  it('gives one row per store with one cell per month, in the pack’s order', () => {
    const rows = storeRows(PACK, 'revenue')
    expect(rows.map(r => r.label)).toEqual(['Nostrand', 'Graham'])
    expect(rows[0].cells.map(c => c.text)).toEqual(['$1,000', '$1,200', '$1,500'])
  })

  it('marks a month a store had not opened in as not trading, with no figure', () => {
    const rows = storeRows(PACK, 'revenue')
    const graham = rows[1]
    expect(graham.cells[0].text).toBe('—')
    expect(graham.cells[0].absent).toBe('not_trading')
    expect(graham.cells[0].note).toMatch(/not trading/i)
  })

  it('says WHY a withheld count is withheld rather than leaving a bare dash', () => {
    const rows = storeRows(PACK, 'activation')
    expect(rows[0].cells[1].text).toBe('—')
    expect(rows[0].cells[1].note).toMatch(/blank on 95%/)
  })

  it('carries the statement’s own reason onto a profit cell nobody could read', () => {
    const rows = storeRows(PACK, 'net_income')
    expect(rows[0].cells[1].text).toBe('—')
    expect(rows[0].cells[1].note).toBe('the statement could not be read')
  })

  it('gives the totals row the pack measured, never a sum of its own', () => {
    const rows = storeRows(PACK, 'revenue')
    const total = rows.find(r => r.isTotal)
    // the screen prints the server's total; summing the visible rows here is what lets a filtered
    // table claim a company figure it never read
    expect(total).toBeUndefined()
  })
})

// ── what the exported file says ───────────────────────────────────────────────────────────────────
describe('monthReviewSheets', () => {
  it('gives nothing for an empty pack', () => {
    expect(monthReviewSheets(null)).toEqual([])
  })

  it('exports one sheet per source — the sales half and the profit and loss', () => {
    const names = monthReviewSheets(PACK).map(s => s.name)
    expect(names).toEqual(['Sales', 'Profit and loss', 'Coverage'])
  })

  it('exports a figure nobody measured as BLANK, never 0', () => {
    const pl = monthReviewSheets(PACK).find(s => s.name === 'Profit and loss')!
    const row = pl.rows.find(r => r.Store === 'Nostrand' && r.Metric === 'Net income')!
    expect(row['Oct 2026']).toBe('')
    expect(row['Nov 2026']).toBe(300)
    // a real negative is a figure, not an absence
    expect(row['Sep 2026']).toBe(-250)
  })

  it('exports the reason beside the blank, because a spreadsheet has no tooltip', () => {
    const sheets = monthReviewSheets(PACK)
    const cov = sheets.find(s => s.name === 'Coverage')!
    const oct = cov.rows.find(r => r.Month === 'Oct 2026')!
    expect(String(oct['Counts comparable'])).toBe('No')
    expect(String(oct['Why'])).toMatch(/blank on 95%/)
    expect(String(oct['Statement'])).toMatch(/could not be read/)
  })

  it('names the company and the scope on the heading, so a filtered file cannot claim the estate',
     () => {
    const sales = monthReviewSheets(PACK).find(s => s.name === 'Sales')!
    expect(sales.heading).toContain('Luxelink Wireless LLC')
    expect(sales.heading).toContain('NY')
  })
})

// ── EVERY FIGURE NAMES THE ROWS BEHIND IT (§CORE-17, owner ask 2026-10-24) ───────────────────────
describe('the drill-down a cell asks for', () => {
  const panel = { schema: 1, figure: { label: 'POS revenue', amount: 10, unit: 'money' },
                  rows: [] } as never
  const withDrill: MonthReviewPack = {
    ...PACK,
    drilldown: { 'month.2026-11.revenue': panel },
    drilldown_refused: { pl_net_income: 'that is a derived statement; open /accounts/pl' },
  }

  it('spells the key exactly as the server does', () => {
    expect(drillKey('2026-11', 'revenue')).toBe('month.2026-11.revenue')
  })

  it('trims what a filter may have padded, so a key cannot miss by a space', () => {
    expect(drillKey(' 2026-11 ', ' revenue ')).toBe('month.2026-11.revenue')
  })

  it('finds the panel the server served', () => {
    expect(drillFor(withDrill, '2026-11', 'revenue')).toBe(panel)
  })

  it('returns null for a figure with no panel rather than an empty one', () => {
    expect(drillFor(withDrill, '2026-10', 'revenue')).toBeNull()
    expect(drillFor(withDrill, '2026-11', 'pl_net_income')).toBeNull()
  })

  it('is null-safe before the first read', () => {
    expect(drillFor(null, '2026-11', 'revenue')).toBeNull()
    expect(drillRefusal(null, 'pl_net_income')).toBe('')
  })

  it('carries the REFUSAL in the server’s words, so the screen never writes its own excuse', () => {
    expect(drillRefusal(withDrill, 'pl_net_income')).toContain('/accounts/pl')
    expect(drillRefusal(withDrill, 'revenue')).toBe('')
  })
})

// ── CLICK-A-HEADER SORTING (owner directive 2026-08-10, "for all reports") ───────────────────────
describe('what a header sorts on', () => {
  const rows = storeRows(PACK, 'revenue')

  it('reads the store name and the market as themselves', () => {
    expect(monthReviewCell(rows[0], 'store', MONTHS)).toBe(rows[0].label)
    expect(monthReviewCell(rows[0], 'market', MONTHS)).toBe(rows[0].market)
  })

  it('sorts a month on its NUMBER, never on the text in the cell', () => {
    const v = monthReviewCell(rows[0], MONTHS[2], MONTHS)
    expect(v).toBe(rows[0].cells[2].value)
    expect(typeof v === 'number' || v === null).toBe(true)
  })

  it('sorts Change on its percentage, so +9% does not sort above +80%', () => {
    expect(monthReviewCell(rows[0], 'change', MONTHS)).toBe(rows[0].changePct)
    expect(rows[0].change).toMatch(/%|—/)
  })

  it('a cell nobody measured sorts as an absence, never as a zero', () => {
    const r = { ...rows[0], cells: rows[0].cells.map(c => ({ ...c, value: null })) }
    expect(monthReviewCell(r, MONTHS[0], MONTHS)).toBeNull()
  })

  it('a column it does not know sorts on nothing rather than guessing', () => {
    expect(monthReviewCell(rows[0], 'not_a_column', MONTHS)).toBeNull()
  })
})
