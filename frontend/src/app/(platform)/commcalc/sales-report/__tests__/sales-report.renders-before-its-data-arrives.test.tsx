// THE REPORTED DEFECT, 2026-12-26: "/commcalc/sales-report — This screen didn't load" (index §CORE-110).
//
// The route's error boundary showed its generic copy with the reference `unavailable`. That blank
// reference IS the diagnosis: Next writes a `digest` only for an error thrown while the SERVER
// renders, so no digest means the throw happened in the browser — which is why every server check
// came back clean (the API answered 200 on every endpoint this page calls, `/health` was green on
// the deployed commit, and the database logged no 5xx).
//
// WHAT IT WAS. A top-level `useMemo` dereferenced `accFields`, a piece of state whose initial value
// is `null` — the distinct-value lists only arrive when the Classification-settings modal fetches
// `/commcalc/sales-fields`. A `useMemo` body runs on every render including the first, so the page
// threw `Cannot read properties of null (reading 'departments')` before any data existed.
//
// EVERY COMPANY, NOT THE ONE THAT REPORTED IT (owner rule 2026-10-30). The crash was in the render
// path, so it needed no particular tenant's data to fire — measured against all four live companies'
// own `/sales-report` payloads on 2026-12-26 and every one of them threw. The shapes below keep what
// differs between them: the house estate reads the daily email feed over four markets, LuxeLink the
// same feed over two, and the two companies with no December upload answer zero rows off the monthly
// upload — one of them a POS with no declared report kinds at all. The point of the sweep is that
// the page renders for a company whose month is EMPTY exactly as it does for one with 600 rows.
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'

// The payloads differ per company; the fetcher is keyed on the active company so one render pass
// cannot be served another company's shape (and so the test cannot accidentally prove one tenant).
let active = 'house'

type Shape = {
  org_id: string
  source: 'daily_sales_feed' | 'raw_sales'
  markets: string[]
  stores: string[]
  periods: string[]
  rows: Record<string, unknown>[]
}

const row = (store: string, salesperson: string, market: string, trans_date: string) => ({
  store, salesperson, market, trans_date,
  txns: 33, activations: 8, byod: 0, upgrades: 2, swaps: 0, lines: 122,
  accessory_rev: 630.3, revenue: 4526.03, gp: 844.8,
})

const SHAPES: Record<string, Shape> = {
  // The house estate: the daily email feed, four markets, a December in progress.
  house: {
    org_id: '00000000-0000-0000-0000-000000000001',
    source: 'daily_sales_feed',
    markets: ['LI', 'NJ', 'NYC', 'PA'],
    stores: ['1 S 60th street', '1115 Liberty Ave'],
    periods: ['November 2026', 'June 2026', 'June 2024'],
    rows: [row('1 S 60th street', 'Jaladhi, Akhila', 'PA', '2026-12-01'),
           row('1115 Liberty Ave', 'Mehmood, Kashif', 'NYC', '2026-12-02')],
  },
  // A second company on the same POS, two markets.
  luxelink: {
    org_id: '854f6d7b-6590-4e4d-88ab-646f560d4f4c',
    source: 'daily_sales_feed',
    markets: ['Chicago', 'NY'],
    stores: ['Cicero', 'Cermark'],
    periods: ['September 2026', 'October 2026', 'November 2026'],
    rows: [row('Cicero', 'Naima', 'Chicago', '2026-12-03')],
  },
  // A company whose December sales file has not been uploaded: zero rows, off the monthly upload.
  // The page must RENDER this and say so, which it cannot do if it throws first.
  vzone: {
    org_id: 'f4f1c16e-2acf-4221-854a-c29a605754a7',
    source: 'raw_sales',
    markets: ['NY'],
    stores: [],
    periods: ['September 2026', 'October 2026', 'November 2026'],
    rows: [],
  },
  // The same, on a POS that declares no report kinds at all — the shape that has nothing anywhere.
  ups_store: {
    org_id: 'ba084e25-adcf-4d4d-9cc5-d3728775513f',
    source: 'raw_sales',
    markets: ['New York'],
    stores: [],
    periods: ['November 2026'],
    rows: [],
  },
}

const salesReport = (s: Shape) => ({
  period: 'December 2026', org_id: s.org_id, source: s.source,
  rows: s.rows, markets: s.markets, stores: s.stores, periods: s.periods,
  totals: { revenue: 4526.03, gp: 844.8, accessory_rev: 630.3, txns: 33, activations: 8, byod: 0, upgrades: 2, swaps: 0 },
  classification_gaps: {},
  shown_rows: s.rows.length, feed_rows: s.source === 'daily_sales_feed' ? s.rows.length : 0,
  raw_rows: s.source === 'raw_sales' ? s.rows.length : 0, filled_days: [],
  source_meta: { primary: s.source, completeness_rows: 0 },
})

vi.mock('@/lib/client', async (orig) => {
  const real = await orig<typeof import('@/lib/client')>()
  return {
    ...real,
    getActiveOrg: () => SHAPES[active].org_id,
    api: vi.fn(async (path: string) => {
      const s = SHAPES[active]
      if (path.includes('/sales-report/narrative')) return { available: false }
      if (path.includes('/commcalc/sales-report?')) return salesReport(s)
      return {}
    }),
  }
})
vi.mock('@/lib/period-context', () => ({
  usePeriod: () => ({ period: 'December 2026', setPeriod: () => {}, periods: ['December 2026'] }),
}))

const Page = (await import('../page')).default

describe('the Sales Report renders before its data arrives', () => {
  for (const company of Object.keys(SHAPES)) {
    it(`renders for ${company} on the first pass, with no distinct-value lists fetched`, async () => {
      active = company
      // The crash was in the very first render pass — before any effect ran — so this render() call
      // is the whole regression. It threw `Cannot read properties of null` until §CORE-110.
      expect(() => render(<Page />)).not.toThrow()
      expect(await screen.findByText(/Sales Report/)).toBeTruthy()
    })
  }

  it('shows the month for a company whose December has not been uploaded', async () => {
    // A company with nothing to show must reach its own empty state, not the error boundary: the
    // transparency line is how the owner tells a missing upload from a broken report.
    active = 'vzone'
    render(<Page />)
    expect(await screen.findByText(/0 rows shown/)).toBeTruthy()
  })
})
