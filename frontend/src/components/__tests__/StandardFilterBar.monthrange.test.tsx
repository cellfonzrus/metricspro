// A MONTH AND A DAY WINDOW INSIDE IT (owner ask 2026-12-15: *"add date arange"* — MA Overview
// cross-check). The bar already had 'month' and 'range'; this is the surface where a report is FILED
// by month (the carrier's stated report is a month, and the period picker lists months) and the
// reader wants a few days of it. 'month' alone cannot ask for the days; 'range' alone cannot ask for
// the month, and dropping the month would change which stored report the page compares against.
//
// Rendered, typed into and read back, in jsdom — proving the bar WIRES the shared value's two day
// fields, rather than a page growing its own pair of inputs beside the standard bar.
import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import StandardFilterBar from '../StandardFilterBar'
import { emptyStandardFilter, type StandardFilterValue } from '@/lib/standard-filters'

const MONTHS = ['October 2026', 'September 2026']

const bar = (value: StandardFilterValue, onChange = vi.fn()) => {
  render(<StandardFilterBar value={value} onChange={onChange} periodMode="month-range"
                            periods={MONTHS} show={{ stores: false, markets: false, reps: false }} />)
  return onChange
}

describe('<StandardFilterBar> month + day window', () => {
  it('renders the month picker AND both day fields', () => {
    bar({ ...emptyStandardFilter('October 2026'), periodTo: '' })
    expect((screen.getByLabelText('Month') as HTMLSelectElement).value).toBe('October 2026')
    expect(screen.getByLabelText('From date')).toBeTruthy()
    expect(screen.getByLabelText('To date')).toBeTruthy()
  })

  it('keeps the month in `period` and the days in their own fields', () => {
    // THE DISTINCTION THAT MATTERS. In 'range' mode `period` IS the start day; here `period` stays
    // the month that selects the stored report, so the two day fields need homes of their own and
    // must never overwrite it.
    const onChange = bar({ ...emptyStandardFilter('October 2026') })
    fireEvent.change(screen.getByLabelText('From date'), { target: { value: '2026-10-05' } })
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ period: 'October 2026', dayFrom: '2026-10-05' }))
  })

  it('emits the end day without disturbing the start or the month', () => {
    const onChange = bar({ ...emptyStandardFilter('October 2026'), dayFrom: '2026-10-05' })
    fireEvent.change(screen.getByLabelText('To date'), { target: { value: '2026-10-09' } })
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ period: 'October 2026', dayFrom: '2026-10-05', dayTo: '2026-10-09' }))
  })

  it('counts a day window as an active filter, so Clear is offered', () => {
    bar({ ...emptyStandardFilter('October 2026'), dayFrom: '2026-10-05' })
    expect(screen.getByText('Clear filters')).toBeTruthy()
  })

  it('Clear removes the day window and keeps the month', () => {
    // A month is not a narrowing on a report filed by month — clearing to no month at all would
    // leave the page with no stored report to compare against.
    const onChange = bar({ ...emptyStandardFilter('October 2026'), dayFrom: '2026-10-05',
                           dayTo: '2026-10-09' })
    fireEvent.click(screen.getByText('Clear filters'))
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ period: 'October 2026', dayFrom: '', dayTo: '' }))
  })

  it('leaves the other two modes exactly as they were', () => {
    const onChange = vi.fn()
    const { unmount } = render(<StandardFilterBar value={emptyStandardFilter('2026-10')}
                                                 onChange={onChange} periodMode="month"
                                                 show={{ stores: false, markets: false, reps: false }} />)
    expect(screen.queryByLabelText('From date')).toBeNull()
    unmount()
    render(<StandardFilterBar value={emptyStandardFilter('2026-10-01')} onChange={onChange}
                              periodMode="range"
                              show={{ stores: false, markets: false, reps: false }} />)
    expect(screen.queryByLabelText('Month')).toBeNull()
    expect(screen.getByLabelText('From date')).toBeTruthy()
  })
})
