// AN EXPORTED FILE MUST SAY WHICH FILTERS PRODUCED IT (index §CORE-85).
//
// THE REPORTED DEFECT, 2026-12-14. The owner exported Executive MTD for December 2026 twice, one
// minute apart, and the two files disagreed: 16 stores / 466 activations / $111,089.06 against
// 1 store / 4 activations / $656.84. Both were CORRECT. The first was filtered to markets
// NYC + NJ + LI, the second to store "1115 Liberty Ave" AND rep "Mehmood, Kashif" — both
// reproduced to the cent against production. Nothing in either file said so: the only thing an
// export records about itself is `Exported by <who> • <when> • MetricsPro`, so two runs under
// different filters are indistinguishable from one report contradicting itself.
//
// THE CLASS, not the instance: a figure must say what it rests on. It is the same class as §58.8
// (the GP figure) and §48.11 (a gap chip that said "vs declared" on the declared basis) — a number
// whose basis is unstated cannot be checked, and the reader's only remaining move is to doubt the
// report. So the fix is not "put the markets in the Executive MTD footer"; it is that EVERY export
// states its own scope, derived from the one value the shared filter bar already drives, so no
// report can print a figure whose filters it declines to name.
//
// `describeStandardFilters` is that one home. It is PURE and takes the SAME `StandardFilterValue`
// the bar reads and writes (`standard-filters.ts`), so a filter the bar can set cannot be a filter
// the footer omits. The server builds the printed sentence from this (app/core/export_scope.py) —
// one shape, both halves — and `harness_export_states_its_filters.py` fails the build if either
// shared export bar stops passing it.
import { describe, expect, it } from 'vitest'
import {
  describeStandardFilters, emptyStandardFilter,
  type SortState, type StandardFilterValue,
} from '@/lib/standard-filters'

const withFilters = (over: Partial<StandardFilterValue>): StandardFilterValue =>
  ({ ...emptyStandardFilter(), ...over })

describe('describeStandardFilters — the filters an export must name', () => {
  // ── THE REPORTED CASE, both files ───────────────────────────────────────────────────────────
  it('names the markets that produced the 16-store December file', () => {
    expect(describeStandardFilters(withFilters({ markets: ['NYC', 'NJ', 'LI'] })))
      .toEqual([{ label: 'Markets', values: ['NYC', 'NJ', 'LI'] }])
  })

  it('names BOTH filters that produced the 1-store December file', () => {
    // The second export was narrowed twice. A footer naming only one of the two would still leave
    // the reader unable to tell the files apart, which is the whole defect.
    expect(describeStandardFilters(withFilters({
      stores: ['1115 Liberty Ave'], reps: ['Mehmood, Kashif'],
    }))).toEqual([
      { label: 'Stores', values: ['1115 Liberty Ave'] },
      { label: 'People', values: ['Mehmood, Kashif'] },
    ])
  })

  it('tells the two reported files apart', () => {
    const a = describeStandardFilters(withFilters({ markets: ['NYC', 'NJ', 'LI'] }))
    const b = describeStandardFilters(withFilters({
      stores: ['1115 Liberty Ave'], reps: ['Mehmood, Kashif'],
    }))
    expect(a).not.toEqual(b)
  })

  // ── NO FILTERS IS AN ANSWER, AND MUST BE STATED ─────────────────────────────────────────────
  // An empty list is the report over everything. It is NOT the same fact as "this surface does not
  // declare its filters", which is `scope: undefined` on the payload — the distinction the 2026-10-30
  // directive insists on ("nothing declared means nothing identified, and the surface says so").
  it('returns an empty list — never undefined — when nothing is narrowing the report', () => {
    const d = describeStandardFilters(emptyStandardFilter())
    expect(Array.isArray(d)).toBe(true)
    expect(d).toEqual([])
  })

  it('does not count the period as a filter in month mode, because the period is already in the title', () => {
    expect(describeStandardFilters(withFilters({ period: '2026-12' }))).toEqual([])
  })

  it('DOES name an explicit date range, which no title carries', () => {
    expect(describeStandardFilters(withFilters({ period: '2026-12-01', periodTo: '2026-12-07' })))
      .toEqual([{ label: 'Dates', values: ['2026-12-01 to 2026-12-07'] }])
  })

  // ── SHOW INACTIVE IS A WIDENING AND STILL CHANGES THE ROWS ──────────────────────────────────
  it('names "show inactive" when it is on, because it changes which rows the file holds', () => {
    expect(describeStandardFilters(withFilters({ showInactive: true })))
      .toEqual([{ label: 'Showing', values: ['inactive stores and people included'] }])
  })

  // ── THE MANAGER FILTER (sibling thread, claude/manager-filter-all-reports) ──────────────────
  // Its one home resolves a manager pick INTO stores/reps, so those carry the detail. But a pick
  // that resolves to nothing visible is an empty set, and an empty set is falsy: left undescribed
  // it would read as "no filter at all" over a file with no rows in it.
  it('names a manager pick, with the labels when the caller has them', () => {
    expect(describeStandardFilters(withFilters({ managers: ['E180'] }),
                                   { managerLabels: { E180: 'Brenda' } }))
      .toEqual([{ label: 'Manager', values: ['Brenda'] }])
  })

  it('falls back to the id rather than dropping an unlabelled manager pick', () => {
    expect(describeStandardFilters(withFilters({ managers: ['E999'] })))
      .toEqual([{ label: 'Manager', values: ['E999'] }])
  })

  it('says a manager pick resolved to no visible coverage, instead of reading as no filter', () => {
    expect(describeStandardFilters(withFilters({ managers: ['E180'] }),
                                   { managerLabels: { E180: 'Brenda' }, managerPickIsEmpty: true }))
      .toEqual([{ label: 'Manager', values: ['Brenda (no visible coverage)'] }])
  })

  // ── A FILTER THE BAR CAN SET CANNOT BE ONE THE FOOTER OMITS ─────────────────────────────────
  // The guard against this drifting: every narrowing key of StandardFilterValue must appear. If the
  // sibling thread (or anybody) adds a fifth narrowing array, this goes red until it is described.
  it('describes every narrowing key the value shape carries', () => {
    const everything = withFilters({
      stores: ['S'], markets: ['M'], reps: ['R'], managers: ['E180'],
      period: '2026-12-01', periodTo: '2026-12-07', showInactive: true,
    })
    const labels = describeStandardFilters(everything).map(d => d.label)
    expect(labels).toEqual(['Dates', 'Markets', 'Stores', 'People', 'Manager', 'Showing'])
  })

  // ── THE DAY WINDOW INSIDE A MONTH (§COMMCALC-127, owner ask 2026-12-15) ──────────────────────
  // The same rule as the date range above, for the mode where the month stays in `period`: a
  // narrowing the shared bar can SET must be a narrowing the exported file NAMES, or two runs of
  // one report disagree and nothing in either file says why (§CORE-85's whole reason).
  it('names a day window inside the month', () => {
    const d = describeStandardFilters(withFilters({ period: 'October 2026', dayFrom: '2026-10-05',
                                                    dayTo: '2026-10-09' }))
    expect(d).toEqual([{ label: 'Dates', values: ['2026-10-05 to 2026-10-09'] }])
  })

  it('names an open-ended day window from either end', () => {
    expect(describeStandardFilters(withFilters({ period: 'October 2026', dayFrom: '2026-10-05' })))
      .toEqual([{ label: 'Dates', values: ['from 2026-10-05'] }])
    expect(describeStandardFilters(withFilters({ period: 'October 2026', dayTo: '2026-10-09' })))
      .toEqual([{ label: 'Dates', values: ['through 2026-10-09'] }])
  })

  it('still names only the month-mode month not at all', () => {
    // A month alone is already in the report's title and file name; it is not a narrowing to print.
    expect(describeStandardFilters(withFilters({ period: 'October 2026' }))).toEqual([])
  })

  it('ignores a sort, which reorders the rows and removes none of them', () => {
    const sort: SortState = { field: 'amount', dir: 'desc' }
    expect(describeStandardFilters(withFilters({ sort }))).toEqual([])
  })

  // ── PURE, AND IT DOES NOT TOUCH WHAT IT WAS GIVEN ───────────────────────────────────────────
  it('does not mutate the value it was handed', () => {
    const v = withFilters({ markets: ['NYC'], stores: ['1115 Liberty Ave'] })
    const before = JSON.stringify(v)
    describeStandardFilters(v)
    expect(JSON.stringify(v)).toBe(before)
  })

  it('survives a partial value from an older caller without throwing', () => {
    // 96 pages hold a StandardFilterValue; a few build it by hand rather than through
    // emptyStandardFilter(), so an absent array must read as "not narrowing", never crash an export.
    expect(describeStandardFilters({} as StandardFilterValue)).toEqual([])
    expect(describeStandardFilters(undefined as unknown as StandardFilterValue)).toEqual([])
  })
})
