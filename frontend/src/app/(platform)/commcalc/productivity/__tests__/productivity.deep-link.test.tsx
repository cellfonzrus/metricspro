// THE STACK RANKER OPENS FROM A LINK (owner ask 2026-12-11, index §COMMCALC-114.8).
//
// WHAT THIS FILE IS FOR, and it is one thing: `/commcalc/productivity?tab=ranking` must render the
// RANKING, and the bare page must still render what it always rendered. The owner asked *"Where is
// the stack ranker"* about a report that had shipped two days earlier — it was the Stack Ranking TAB
// of this page, held in `useState`, so no tile, menu row or shared link could open it. A dashboard
// tile that lands on the wrong tab is that same defect with a tile in front of it, and it has no
// visible symptom in a build: the page renders, the tabs are all there, the link simply does not do
// what it says. So it is pinned here, against the REAL `useUrlTab` hook and the REAL page.
//
// The arithmetic is NOT re-proved here — it is the server's (`harness_rep_productivity_rank.py`,
// `tests/unit/test_productivity_per_scheduled_hour.py`, and the three-tenant endpoint test). What is
// proved here is the wiring: which tab the URL selects, which endpoint that tab then asks, and that
// an unknown tab degrades to the page rather than to a blank screen.
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'

const calls: string[] = []
let SEARCH = ''

// Only `next/navigation` is faked, and only to say what the URL is — the hook under test is the real
// `lib/useUrlTab`, so this proves the page's wiring to it rather than a copy of its behaviour.
vi.mock('next/navigation', () => ({
  usePathname: () => '/commcalc/productivity',
  useSearchParams: () => new URLSearchParams(SEARCH),
}))

const RANK_PAYLOAD = {
  period: '2026-11',
  grain: 'person',
  people_count: 1,
  hours_basis: 'scheduled',
  // The server's own provenance sentence. Kept DELIBERATELY free of a relation name here: the
  // infra-names lock sweeps every frontend file, this one included, and a fixture is not the place
  // to reintroduce a word the lock exists to keep out of rendered copy. The test asserts nothing
  // about this string.
  hours_basis_source: 'the published schedule',
  items: [],
  filters: { stores: [], markets: [], reps: [] },
  rows: [{
    rank: 1, rep: 'A PERSON', market: 'M1', score: 88.5,
    spellings: ['A PERSON'], stores: ['S-1'],
    values: { scheduled_hours: 100, boxes_per_sched_hour: 0.25 },
    person_targets: { activations: 20, accessories: 1000 },
    person_achieved: { activations: 25, accessories: 1200 },
    target_basis: 'measured', target_reason: null,
  }],
  excused: [], hours_unmeasured: [],
}
const PROD_PAYLOAD = {
  period: '2026-11', hours_basis: 'scheduled', stores: [],
  filters: { stores: [], markets: [], reps: [] },
  totals: {}, hours_unmeasured: [],
}

vi.mock('@/lib/client', () => ({
  api: (url: string) => {
    calls.push(url)
    return Promise.resolve(url.includes('/rankings/') ? RANK_PAYLOAD : PROD_PAYLOAD)
  },
  fmt: (n: number) => `$${Number(n || 0).toFixed(2)}`,
  getActiveOrg: () => '',
}))
vi.mock('@/lib/period-context', () => ({ usePeriod: () => ({ period: '2026-11' }) }))
vi.mock('@/components/ReportExportBar', () => ({
  // The Send / export bar is the shared one and is proved where it lives; here it only has to be
  // on screen, because a report without it is a report the owner cannot send.
  default: ({ title }: { title: string }) => <div data-testid="export-bar">{title}</div>,
}))
vi.mock('../_lib/googleRatings', () => ({
  GoogleRatingChips: () => null,
  ratingsText: () => '',
  useGoogleRatings: () => ({ ratings: {}, hasGoogle: false }),
}))

import ProductivityPage from '../page'

beforeEach(() => { calls.length = 0; SEARCH = '' })

describe('the stack ranker is addressable', () => {
  it('?tab=ranking opens the RANKING, and asks the rankings endpoint for it', async () => {
    SEARCH = 'tab=ranking'
    render(<ProductivityPage />)
    await waitFor(() => expect(calls.length).toBeGreaterThan(0))
    expect(calls.some((u) => u.includes('/productivity/rankings/'))).toBe(true)
    // The ranking's own columns, which no other tab renders.
    await waitFor(() => expect(screen.queryAllByText('Boxes/sched hr').length).toBeGreaterThan(0))
    expect(screen.queryAllByText(/Activations: target/).length).toBeGreaterThan(0)
  })

  it('the bare page still opens the productivity tab — no existing link changes meaning', async () => {
    render(<ProductivityPage />)
    await waitFor(() => expect(calls.length).toBeGreaterThan(0))
    expect(calls.some((u) => u.includes('/productivity/rankings/'))).toBe(false)
    expect(calls.some((u) => /\/commcalc\/productivity\/\d{4}/.test(u))).toBe(true)
  })

  it('an unknown tab degrades to the page, never to a blank screen', async () => {
    SEARCH = 'tab=nonsense'
    render(<ProductivityPage />)
    await waitFor(() => expect(calls.length).toBeGreaterThan(0))
    expect(calls.some((u) => u.includes('/productivity/rankings/'))).toBe(false)
    expect(screen.queryAllByText(/Productivity & Reviews/).length).toBeGreaterThan(0)
  })

  it('the ranking carries the Send / export bar, like every other report', async () => {
    SEARCH = 'tab=ranking'
    render(<ProductivityPage />)
    await waitFor(() => expect(screen.queryAllByTestId('export-bar').length).toBeGreaterThan(0))
    expect(screen.getByTestId('export-bar').textContent).toContain('Stack Ranking')
  })

  it('the filters reach the server on the ranking, not just on the productivity tab', async () => {
    SEARCH = 'tab=ranking'
    render(<ProductivityPage />)
    await waitFor(() => expect(calls.length).toBeGreaterThan(0))
    const u = calls.find((c) => c.includes('/productivity/rankings/')) || ''
    expect(u).toContain('hours_basis=scheduled')
  })
})
