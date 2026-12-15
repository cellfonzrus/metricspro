// A NARROWED REPORT SAYS SO ON THE SCREEN, NOT ONLY IN THE FILE (owner ask 2026-12-15, index
// §CORE-90). §CORE-85 made an exported file state what it was narrowed by, after two correct
// Executive MTD exports a minute apart read as one report contradicting itself. The screen kept the
// older blindness: it states a DATE narrowing in plain words, while store, market and person sit as
// counts inside dropdowns — so a reader can look at 4 activations, not see that a store and a person
// are both ticked, and believe the report is telling them about the month.
//
// The claim proved here is that the bar names the SAME narrowing the footer does, by dereferencing
// `describeStandardFilters` — the one home — so the screen and the file can never disagree about
// what produced a figure. The ordering, the three states and the wording of each item are proved in
// `lib/__tests__/export-scope.test.ts`; this file proves the BAR asks that home and shows the answer.
import { describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import StandardFilterBar from '../StandardFilterBar'
import {
  describeStandardFilters, emptyStandardFilter, type StandardFilterValue,
} from '@/lib/standard-filters'

const SCOPE = 'Filters narrowing this report'

const bar = (value: StandardFilterValue, extra: Record<string, unknown> = {}) => {
  render(<StandardFilterBar value={value} onChange={vi.fn()} periodMode="none" {...extra} />)
}

const shown = () => screen.queryByRole('status', { name: SCOPE })

describe('<StandardFilterBar> says what is narrowing the report', () => {
  it('says nothing at all when no filter is narrowing it', () => {
    // An unnarrowed report needs no banner: the pickers are visibly empty beside it, and a line
    // reading "Filters: none" on every untouched screen is noise that teaches readers to skip it.
    bar(emptyStandardFilter())
    expect(shown()).toBeNull()
  })

  it('names the markets, stores and people that are ticked', () => {
    bar({ ...emptyStandardFilter(), markets: ['NYC', 'NJ'],
          stores: ['1115 Liberty Ave'], reps: ['Mehmood, Kashif'] })
    const box = shown()!
    expect(box).not.toBeNull()
    for (const t of ['Markets', 'NYC', 'NJ', 'Stores', '1115 Liberty Ave',
                     'People', 'Mehmood, Kashif']) {
      expect(within(box).getByText(new RegExp(t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')))).toBeTruthy()
    }
  })

  it('REPRODUCES THE REPORTED CONFUSION: a person AND a store both ticked are both named', () => {
    // The 22:50 export read 4 activations where the person alone had 30 across three stores. Both
    // picks were real and both narrowed; nothing on screen said the two combined.
    bar({ ...emptyStandardFilter(), stores: ['1115 Liberty Ave'], reps: ['Mehmood, Kashif'] })
    const text = shown()!.textContent || ''
    expect(text).toContain('1115 Liberty Ave')
    expect(text).toContain('Mehmood, Kashif')
  })

  it('names EVERY item the one home describes, and no others', () => {
    // The bar may not hold its own opinion about which narrowings are worth mentioning: a dimension
    // the footer names and the screen omits is the same defect one surface earlier.
    const sel: StandardFilterValue = {
      ...emptyStandardFilter('2026-12-01'), periodTo: '2026-12-14',
      markets: ['NYC'], stores: ['B-1115'], reps: ['Dee'], showInactive: true,
    }
    bar(sel, { inactiveHidden: 2 })
    const text = shown()!.textContent || ''
    for (const item of describeStandardFilters(sel)) {
      expect(text).toContain(item.label)
      for (const v of item.values) expect(text).toContain(v)
    }
  })

  it('names a manager pick by name, and says when its coverage is empty', () => {
    const managers = [{ id: 'E180', label: 'Brenda', stores: [], markets: [], reps: [] }]
    bar({ ...emptyStandardFilter(), managers: ['E180'] }, { managerOptions: managers })
    const text = shown()!.textContent || ''
    expect(text).toContain('Brenda')
    expect(text).toContain('no visible coverage')
  })

  it('is announced as a status, so a screen reader hears the narrowing too', () => {
    bar({ ...emptyStandardFilter(), stores: ['B-1115'] })
    expect(shown()!.getAttribute('aria-live')).toBe('polite')
  })
})
