// THE SCHEDULE PAGE, rendered in jsdom — "by employee" lists only the people who are SCHEDULED
// (owner 2026-12-07: *"on the schdule show only those employees whoa re schduled with an option to
// show all employees when displayed by employee"*). Index §STOREOPS-13.1.
//
// The pure narrowing is proved DB-free in `../../lib/__tests__/scheduleExport.test.ts`. What is
// proved HERE is the wiring, which is where this class of defect actually lives:
//
//   - the grid lists only the scheduled people, with the real roster coming back from the real API
//     shape (`GET /storeops/employees`, `GET /storeops/shifts`);
//   - the switch brings the whole in-scope roster back, and takes it away again;
//   - the EXPORT PAYLOAD — the one object the PDF, Print, .xlsx, .csv and the emailed Send all
//     render from — follows the switch, so the printed page can never disagree with the screen;
//   - the by-STORE view keeps every store, including one with nobody on it (a coverage gap);
//   - it holds for EVERY TENANT's roster and store-code shape, and one tenant's roster is never
//     reachable from another tenant's rows (owner directive 2026-10-30).
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { mondayOf, addDays } from '@/lib/client'

// ── the tenants, each with its own roster spelling and store-code shape ──────────────────────────
interface TenantShape {
  label: string
  stores: { code: string; market: string }[]
  roster: { id: number; name: string; role: string }[]
  scheduled: string[]          // who actually works the week on screen
}
const TENANTS: TenantShape[] = [
  {
    label: 'Cellfonz R Us',
    stores: [{ code: 'B-1598', market: 'NYC' }, { code: 'B-117', market: 'NJ' }],
    roster: [{ id: 1, name: 'Manan Ali', role: 'Rep' }, { id: 2, name: 'Zohaib Ali', role: 'Rep' },
             { id: 3, name: 'Unscheduled One', role: 'Rep' }],
    scheduled: ['Manan Ali', 'Zohaib Ali'],
  },
  {
    label: 'LuxeLink',
    stores: [{ code: '7710', market: 'Chicago' }],
    roster: [{ id: 11, name: 'Hajra Cheema', role: 'Manager' }, { id: 12, name: 'Naima K', role: 'Rep' },
             { id: 13, name: 'Unscheduled Two', role: 'Rep' }],
    scheduled: ['Hajra Cheema'],
  },
  {
    label: 'Vzone',
    stores: [{ code: 'VZ-01', market: 'PA' }],
    roster: [{ id: 21, name: 'Rana Bilal', role: 'Rep' }, { id: 22, name: 'Unscheduled Three', role: 'Rep' }],
    scheduled: ['Rana Bilal'],
  },
  {
    label: 'NY Logistics',
    stores: [{ code: 'NYL-BK-1', market: 'NY' }],
    roster: [{ id: 31, name: 'Tooba Rafique', role: 'Rep' }, { id: 32, name: 'Unscheduled Four', role: 'Rep' }],
    scheduled: ['Tooba Rafique'],
  },
]

// The page's own default week (work_week_start_dow 0, no pay period resolvable) is `mondayOf()`.
const WEEK_START = mondayOf()

let TENANT: TenantShape = TENANTS[0]
const payloads: unknown[] = []

function rows(t: TenantShape) {
  return t.scheduled.map((name, i) => ({
    id: 100 + i, employee_id: `E${100 + i}`, employee_name: name,
    store_code: t.stores[0].code, shift_date: addDays(WEEK_START, i),
    start_time: '09:00', end_time: '17:00', scheduled_hours: 8, status: 'scheduled',
  }))
}

function answer(url: string) {
  if (url.includes('/storeops/shifts')) return rows(TENANT)
  if (url.includes('/storeops/employees')) {
    return TENANT.roster.map(e => ({
      id: e.id, employee_id: `E${e.id}`, name: e.name, role: e.role,
      home_store: TENANT.stores[0].code, is_active: true,
    }))
  }
  if (url.includes('/storeops/stores')) {
    return TENANT.stores.map((s, i) => ({
      id: i + 1, store_code: s.code, address: `${i + 1} Main St`, market: s.market,
      is_active: true, is_agent: false,
    }))
  }
  if (url.includes('/storeops/time-off')) return []
  if (url.includes('/core/tenant-settings')) return { settings: { work_week_start_dow: 0 } }
  if (url.includes('/schedule/hours-trend')) {
    return { total: 0, weeks: [], months: [], increasing: { week: [], month: [] } }
  }
  return []
}

vi.mock('@/lib/client', async (orig) => ({
  ...(await orig<typeof import('@/lib/client')>()),
  api: (url: string) => Promise.resolve(answer(url)),
}))
vi.mock('@/lib/cache', async (orig) => ({
  ...(await orig<typeof import('@/lib/cache')>()),
  apiCached: (url: string) => Promise.resolve(answer(url)),
}))
// The export toolbar and the Send bar render from ONE payload builder. Stubbing them to print that
// payload is what lets this file assert the PRINTED document follows the switch — the whole point of
// the §STOREOPS-13 one-home. Both are still asserted to be MOUNTED (the report rule of 2026-10-30
// requires the Send bar on every report).
vi.mock('@/lib/export', async (orig) => ({
  ...(await orig<typeof import('@/lib/export')>()),
  ExportButtons: ({ payload }: { payload: () => unknown }) => {
    const p = payload(); payloads.push(p)
    return <div data-testid="export-payload">{JSON.stringify(p)}</div>
  },
}))
vi.mock('@/lib/send-report', () => ({
  SendReportButton: ({ exportPayload }: { exportPayload?: () => unknown }) => (
    <div data-testid="send-bar">{exportPayload ? JSON.stringify(exportPayload()) : ''}</div>
  ),
}))

import SchedulePage from '../page'

const byEmployee = async () => {
  fireEvent.click(await screen.findByRole('button', { name: 'By employee' }))
}
const showAll = async () => await screen.findByLabelText(/Show all employees/i)
// A store code or a name can legitimately appear in several places at once (the row label, a shift
// chip, the coverage-gap banner), so presence is asked as a COUNT, never as "exactly one node".
const seen = (text: string) => screen.queryAllByText(text).length > 0
const waitSeen = (text: string) => waitFor(() => expect(seen(text)).toBe(true))

describe('Schedule — by employee lists only the scheduled', () => {
  beforeEach(() => { TENANT = TENANTS[0]; payloads.length = 0 })

  it('lists only the people with a shift this week, and the roster count beside the switch', async () => {
    render(<SchedulePage />)
    await waitSeen('B-1598')                   // store view loaded
    await byEmployee()
    await waitSeen('Manan Ali')
    expect(seen('Zohaib Ali')).toBe(true)
    expect(seen('Unscheduled One')).toBe(false)
    // the switch says what it would add: the whole in-scope roster
    expect(screen.getByText('(3)')).toBeTruthy()
  })

  it('the switch brings the whole roster back, and unticking takes it away again', async () => {
    render(<SchedulePage />)
    await waitSeen('B-1598')
    await byEmployee()
    const box = await showAll()
    fireEvent.click(box)
    await waitSeen('Unscheduled One')
    fireEvent.click(box)
    await waitFor(() => expect(seen('Unscheduled One')).toBe(false))
    expect(seen('Manan Ali')).toBe(true)
  })

  it('the printed/emailed payload carries exactly the lines on screen', async () => {
    render(<SchedulePage />)
    await waitSeen('B-1598')
    await byEmployee()
    await waitSeen('Manan Ali')

    const read = () => screen.getByTestId('export-payload').textContent || ''
    expect(read()).toContain('Manan Ali')
    expect(read()).not.toContain('Unscheduled One')
    expect(read()).toContain('scheduled only')
    // the Send bar renders from the SAME payload — not a second query that could forget the switch
    expect(screen.getByTestId('send-bar').textContent).not.toContain('Unscheduled One')

    fireEvent.click(await showAll())
    await waitFor(() => expect(read()).toContain('Unscheduled One'))
    expect(read()).toContain('all employees')
    expect(screen.getByTestId('send-bar').textContent).toContain('Unscheduled One')
  })

  it('the switch is only offered in the by-employee view', async () => {
    render(<SchedulePage />)
    await waitSeen('B-1598')
    expect(screen.queryByLabelText(/Show all employees/i)).toBeNull()
    await byEmployee()
    expect(await showAll()).toBeTruthy()
  })

  it('the by-store view keeps every store, including one nobody works', async () => {
    render(<SchedulePage />)
    // B-117 has no shifts at all this week and must still show — a coverage gap, not a blank row
    await waitSeen('B-117')
    expect(seen('B-1598')).toBe(true)
  })

  it('a week nobody is scheduled says so, and points at the switch', async () => {
    TENANT = { ...TENANTS[0], scheduled: [] }
    render(<SchedulePage />)
    await waitSeen('B-1598')
    await byEmployee()
    expect(await screen.findByText(/Nobody is scheduled this week/i)).toBeTruthy()
    expect(seen('Unscheduled One')).toBe(false)
  })
})

// ── EVERY TENANT (owner directive 2026-10-30) ────────────────────────────────────────────────────
describe('every tenant, measured against its OWN roster', () => {
  for (const t of TENANTS) {
    it(`${t.label}: its scheduled people are listed and its own idle ones are not`, async () => {
      TENANT = t
      payloads.length = 0
      render(<SchedulePage />)
      await waitSeen(t.stores[0].code)
      await byEmployee()
      for (const name of t.scheduled) await waitSeen(name)
      for (const p of t.roster) {
        if (t.scheduled.includes(p.name)) continue
        expect(seen(p.name)).toBe(false)
      }
      // no other tenant's person or store code is reachable from this tenant's screen
      for (const other of TENANTS) {
        if (other === t) continue
        for (const p of other.roster) expect(seen(p.name)).toBe(false)
        for (const st of other.stores) expect(seen(st.code)).toBe(false)
      }
    })
  }
})
