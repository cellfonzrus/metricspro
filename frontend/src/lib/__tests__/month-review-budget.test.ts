/** MONTH REVIEW — filling the profit-and-loss columns in, one month at a time.
 *
 *  Owner, 2026-12-07, verbatim: *"the month over momnth shows in cellfonz rus but does not give any
 *  data"*.
 *
 *  THE DEFECT. `statement_engine.profit_by_store` costs what the tenant's books cost — 15.8s a
 *  month on LuxeLink, 55.1s on Cellfonz R Us — and the pack built one per month in a single
 *  request. Gunicorn abandons a request after 120 seconds; the Cellfonz pack needed 267, so its
 *  worker was killed every time and this screen fell through to "no store in this scope traded".
 *  The server now spends what one request may and NAMES the months it did not reach, which is why
 *  this file exists: the screen asks for those months one at a time and folds each answer in.
 *
 *  WHAT A MERGE MAY NOT DO, and each of these would be a live defect:
 *   · restate a figure it was not asked about — only that month's P&L fields move;
 *   · blank a store the patch does not name, which would turn a slow month into a month of
 *     nothing (the fake-zero class this report refuses everywhere else);
 *   · merge a patch whose OWN budget ran out, which would write an absence over an absence.
 */
import { describe, expect, it } from 'vitest'
import { mergePlMonth, type MonthReviewPack } from '@/lib/month-review'

const MONTHS = ['2026-09', '2026-10', '2026-11']
const PENDING = 'this month’s profit and loss takes longer than one request may spend'

function cell(over: Record<string, unknown> = {}) {
  return {
    revenue: 1000, gross_profit: 300, phone: 5, absent: null, suppressed: null,
    pl: null, pl_revenue: null, pl_gross_profit: null, pl_opex: null, pl_net_income: null,
    pl_reason: PENDING, ...over,
  }
}

function pack(over: Partial<MonthReviewPack> = {}): MonthReviewPack {
  return {
    company: 'Cellfonz R Us',
    months: MONTHS,
    latest: '2026-11',
    previous: '2026-10',
    metrics: [{ key: 'revenue', label: 'POS revenue', kind: 'money', source: 'sales' }],
    markets: ['Queens'],
    stores: [
      { store_key: '1 Main St', label: '1 Main St', store_code: 'B-1', market: 'Queens',
        months: { '2026-09': cell(), '2026-10': cell(), '2026-11': cell() }, change: {} },
      { store_key: '2 High St', label: '2 High St', store_code: 'B-2', market: 'Queens',
        months: { '2026-09': cell(), '2026-10': cell(), '2026-11': cell() }, change: {} },
    ],
    totals: {
      months: Object.fromEntries(MONTHS.map(m => [m, { revenue: 2000, pl_net_income: null }])),
      change: {},
    },
    coverage: {
      classification: {}, classification_note: '',
      device_vocabulary: { declared: true, departments: ['Phones'], basis: 'declared' },
      profit: Object.fromEntries(MONTHS.map(m => [m, { reason: PENDING }])),
    },
    pl_computed: ['2026-11'],
    pl_pending: ['2026-10', '2026-09'],
    ...over,
  }
}

/** One month's answer, as the server sends it back for `pl_months=2026-10`. */
function patchFor(month: string, over: Partial<MonthReviewPack> = {}): MonthReviewPack {
  const p = pack({ pl_computed: [month], pl_pending: MONTHS.filter(m => m !== month) })
  p.stores = p.stores.map((r, i) => ({
    ...r,
    months: {
      ...r.months,
      [month]: cell({
        pl: { revenue: 100 + i, cogs: 10, opex: 20, gross_profit: 90, net_income: 70 + i },
        pl_revenue: 100 + i, pl_gross_profit: 90, pl_opex: 20, pl_net_income: 70 + i,
        pl_reason: null,
      }),
    },
  }))
  p.totals.months[month] = { revenue: 2000, pl_revenue: 201, pl_gross_profit: 180,
                             pl_opex: 40, pl_net_income: 141 }
  p.coverage.profit[month] = { readable: true, measured: true, reason: '' }
  return { ...p, ...over }
}

describe('mergePlMonth', () => {
  it('fills the asked-for month in', () => {
    const out = mergePlMonth(pack(), patchFor('2026-10'), '2026-10')!
    const row = out.stores[0].months['2026-10']
    expect(row.pl_net_income).toBe(70)
    expect(row.pl_reason).toBeNull()
    expect(row.pl).toEqual({ revenue: 100, cogs: 10, opex: 20, gross_profit: 90, net_income: 70 })
  })

  it('leaves the sales half of that month exactly as it was', () => {
    const out = mergePlMonth(pack(), patchFor('2026-10'), '2026-10')!
    const row = out.stores[0].months['2026-10']
    expect(row.revenue).toBe(1000)
    expect(row.gross_profit).toBe(300)
    expect(row.phone).toBe(5)
  })

  it('does not touch any other month', () => {
    const before = pack()
    const out = mergePlMonth(before, patchFor('2026-10'), '2026-10')!
    for (const m of ['2026-09', '2026-11']) {
      expect(out.stores[0].months[m]).toEqual(before.stores[0].months[m])
    }
  })

  it('moves the month to computed and off the pending list', () => {
    const out = mergePlMonth(pack(), patchFor('2026-10'), '2026-10')!
    expect(out.pl_computed).toEqual(['2026-10', '2026-11'])
    expect(out.pl_pending).toEqual(['2026-09'])
  })

  it('adds up that month in the totals row too', () => {
    const out = mergePlMonth(pack(), patchFor('2026-10'), '2026-10')!
    expect(out.totals.months['2026-10'].pl_net_income).toBe(141)
    expect(out.totals.months['2026-10'].revenue).toBe(2000)
    expect(out.totals.months['2026-11'].pl_net_income).toBeNull()
  })

  it('carries the month’s coverage reason across, so the summary agrees with the cells', () => {
    const out = mergePlMonth(pack(), patchFor('2026-10'), '2026-10')!
    expect(out.coverage.profit['2026-10'].reason).toBe('')
    expect(out.coverage.profit['2026-09'].reason).toBe(PENDING)
  })

  it('keeps a store the patch does not name pending, rather than blanking it', () => {
    const p = patchFor('2026-10')
    p.stores = [p.stores[0]]
    const out = mergePlMonth(pack(), p, '2026-10')!
    expect(out.stores[0].months['2026-10'].pl_net_income).toBe(70)
    expect(out.stores[1].months['2026-10'].pl_net_income).toBeNull()
    expect(out.stores[1].months['2026-10'].pl_reason).toBe(PENDING)
  })

  it('refuses a patch whose own budget ran out, so an absence is never written over an absence',
    () => {
      const before = pack()
      const p = patchFor('2026-10', { pl_computed: [], pl_pending: MONTHS })
      expect(mergePlMonth(before, p, '2026-10')).toBe(before)
    })

  it('refuses a month the pack is not showing', () => {
    const before = pack()
    expect(mergePlMonth(before, patchFor('2026-08'), '2026-08')).toBe(before)
  })

  it.each([null, undefined, '', '   '])('is a no-op for %p', (month) => {
    const before = pack()
    expect(mergePlMonth(before, patchFor('2026-10'), month as string)).toBe(before)
  })

  it('is a no-op when there is no pack or no patch yet', () => {
    expect(mergePlMonth(null, patchFor('2026-10'), '2026-10')).toBeNull()
    const before = pack()
    expect(mergePlMonth(before, null, '2026-10')).toBe(before)
  })

  it('does not mutate the pack it was given', () => {
    const before = pack()
    const snapshot = JSON.stringify(before)
    mergePlMonth(before, patchFor('2026-10'), '2026-10')
    expect(JSON.stringify(before)).toBe(snapshot)
  })

  it('folds three answers in one after another, arriving in any order', () => {
    let out = pack()
    for (const m of ['2026-09', '2026-10']) out = mergePlMonth(out, patchFor(m), m)!
    expect(out.pl_pending).toEqual([])
    expect(out.pl_computed).toEqual(['2026-09', '2026-10', '2026-11'])
    for (const m of ['2026-09', '2026-10']) {
      expect(out.stores[0].months[m].pl_net_income).toBe(70)
      expect(out.stores[1].months[m].pl_net_income).toBe(71)
    }
  })
})
