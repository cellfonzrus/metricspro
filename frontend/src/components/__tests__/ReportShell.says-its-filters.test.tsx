// A NARROWED REPORT SAYS SO ON THE SCREEN — the <ReportShell> half (owner ask 2026-12-15, §CORE-91).
//
// The shell carries filters the shared bar does not: the month selector, its own day range, its own
// store and person pickers, and the typed `custom` clauses. Those narrow a report exactly as the
// bar's do and were equally silent on screen.
//
// EACH SURFACE NAMES WHAT IT OWNS, AND ONLY THAT. Most adopting pages render a <StandardFilterBar>
// AND a <ReportShell> over the same value, so a shell that also named the bar's picks would print
// the same narrowing twice on one screen — and a reader seeing "Stores: 1115 Liberty Ave" in two
// places has to work out whether that is one filter or two. The EXPORTED FILE still carries the
// union, because a file has no bar beside it to read.
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { emptyStandardFilter } from '@/lib/standard-filters'
import type { ExportPayload, ExportScopeItem } from '@/lib/export'

type Row = { store: string; rep: string; amount: number }

// The export payload is built inside the shell and handed to <ExportButtons>; capturing it here is
// the only way to assert what a FILE would carry without rendering a workbook.
const captured: ExportPayload[] = []
vi.mock('@/lib/export', async (orig) => {
  const real = await orig<typeof import('@/lib/export')>()
  return {
    ...real,
    ExportButtons: ({ payload }: { payload: () => ExportPayload }) => (
      <button onClick={() => captured.push(payload())}>capture-export</button>
    ),
  }
})
vi.mock('@/components/SendReportButton', () => ({ default: () => null }))

const ReportShell = (await import('../ReportShell')).default

const cols = [
  { header: 'Store', field: 'store', get: (r: Row) => r.store },
  { header: 'Person', field: 'rep', role: 'rep' as const, get: (r: Row) => r.rep },
  { header: 'Amount', field: 'amount', type: 'number' as const, align: 'right' as const,
    get: (r: Row) => r.amount },
]
const rows = [
  { store: '1115 Liberty Ave', rep: 'Mehmood, Kashif', amount: 92.6 },
  { store: '509 Nostrand Ave', rep: 'Mehmood, Kashif', amount: 410.0 },
  { store: '509 Nostrand Ave', rep: 'Dee', amount: 77.0 },
]

const SCOPE = 'Filters narrowing this report'
const shell = (props: Record<string, unknown> = {}) =>
  render(<ReportShell title="Test report" columns={cols} rows={rows} {...props} />)
const shown = () => screen.queryByRole('status', { name: SCOPE })

describe('<ReportShell> says what is narrowing the report', () => {
  it('says nothing while nothing of its own is narrowing the rows', () => {
    shell()
    expect(shown()).toBeNull()
  })

  it('names its OWN store pick', () => {
    shell()
    fireEvent.change(screen.getByLabelText('Filter by Store'),
                     { target: { value: '1115 Liberty Ave' } })
    expect(within(shown()!).getByText(/1115 Liberty Ave/)).toBeTruthy()
  })

  it('names its OWN person pick', () => {
    shell()
    fireEvent.change(screen.getByLabelText('Filter by Person'),
                     { target: { value: 'Dee' } })
    expect(within(shown()!).getByText(/Dee/)).toBeTruthy()
  })

  it('names a typed clause with its column, its operator AND its value', () => {
    // "Amount 100" is three different filters depending on the operator, so all three are named.
    shell()
    fireEvent.click(screen.getByText('＋ Filter'))
    // Found by what each select OFFERS, never by position: the shell renders a rep and a store
    // picker before these, so an index would silently move the day a control is added.
    const boxes = screen.getAllByRole('combobox') as HTMLSelectElement[]
    const has = (b: HTMLSelectElement, v: string) =>
      [...b.options].some(o => o.value === v || o.textContent === v)
    // The GROUP BY select offers the same columns plus a blank "no grouping" option; the clause's
    // own field select has no blank, which is what tells the two apart.
    const fieldSel = boxes.find(b => has(b, 'amount') && !has(b, ''))!
    const opSel = boxes.find(b => has(b, 'contains') && has(b, '≥'))!
    fireEvent.change(fieldSel, { target: { value: 'amount' } })
    fireEvent.change(opSel, { target: { value: '≥' } })
    fireEvent.change(screen.getByPlaceholderText('value'), { target: { value: '100' } })
    const text = shown()!.textContent || ''
    expect(text).toContain('Amount')
    expect(text).toContain('≥ 100')
  })

  it('says nothing for a clause with no value yet — an unfinished filter narrows nothing', () => {
    shell()
    fireEvent.click(screen.getByText('＋ Filter'))
    expect(shown()).toBeNull()
  })

  it('does NOT repeat what the shared bar already names beside it', () => {
    shell({ filters: { ...emptyStandardFilter(), stores: ['1115 Liberty Ave'], reps: ['Dee'] } })
    expect(shown()).toBeNull()
  })

  it('still hands the EXPORTED FILE the union of both, because a file has no bar to read', () => {
    captured.length = 0
    shell({ filters: { ...emptyStandardFilter(), markets: ['NYC'] } })
    fireEvent.change(screen.getByLabelText('Filter by Store'),
                     { target: { value: '1115 Liberty Ave' } })
    fireEvent.click(screen.getByText('capture-export'))
    const labels = (captured[0]?.scope || []).map((i: ExportScopeItem) => i.label)
    expect(labels).toContain('Markets')   // the bar's, which the screen leaves to the bar
    expect(labels).toContain('Store')     // the shell's own
  })

  it('is announced as a status, so a screen reader hears the narrowing too', () => {
    shell()
    fireEvent.change(screen.getByLabelText('Filter by Store'),
                     { target: { value: '1115 Liberty Ave' } })
    expect(shown()!.getAttribute('aria-live')).toBe('polite')
  })
})
