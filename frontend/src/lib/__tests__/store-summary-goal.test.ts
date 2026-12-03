// A STORE SUMMARY ROW IS REPORTED AGAINST A GOAL THE TENANT CHOSE, NOT ONE THE SCREEN NAMES.
//
// Owner, 2026-12-03, after the goal-measure change shipped: *"i addded the tablets to teh target but
// it does not appear int eh store target and neifther it gives the emplloye target"*.
//
// MEASURED FIRST, LIVE. The server was already complete: Vzone's axis carries `tablets`,
// `/targets/{period}/summary` returns its monthly 70 / today 8.2 / need 70 for store Ave U, and
// `rep_targets` carries each person's own share of it (Mailk 31, Shweta 21, Shakhnozakhon 18, which
// foot to 70). Nothing on the server needed changing. TWO TABLES could not show any of it:
//
//   · "Store Summary — Activations & Trending" read `s.categories?.activations` and
//     `s.categories?.accessories` BY NAME, and its column headers were a fixed list. No declared
//     goal has ever been able to appear there — not a tablet, not NY Logistics' drop-offs or
//     printing — in any tenant.
//   · "Reps at this store" filtered the axis to `source === 'sales_feed'` AND to keys present on
//     the per-rep MTD payload, which carries only the four built-ins. So a declared goal had no
//     per-rep column even once a measure was named.
//
// This is §CORE-44's defect one layer up: the axis has ONE home and these two tables kept a private
// copy of which categories exist. The fix is that neither table names a category: the row's goal is
// PICKED from the axis, and a cell asks what the payload answers.
import { describe, it, expect } from 'vitest'
import {
  summaryGoalOptions, defaultSummaryGoal, storeGoalCells, repGoalCell,
  type SummaryAxisCat, type StoreSummaryRow, type RepMtdRow, type RepGoalRow,
} from '@/lib/store-summary'

const AXIS: SummaryAxisCat[] = [
  { key: 'activations', label: 'Activations', unit: 'count', source: 'sales_feed' },
  { key: 'accessories', label: 'Accessories', unit: 'dollars', source: 'sales_feed' },
  // A tenant's OWN goal, measured from the feed (a measure was named) …
  { key: 'tablets', label: 'Tablets', unit: 'count', source: 'sales_feed' },
  // … and one a rep still types in at closing.
  { key: 'printing', label: 'Printing', unit: 'dollars', source: 'declared' },
]

const STORE: StoreSummaryRow = {
  store_code: 'AVE U',
  categories: {
    activations: { unit: 'count', monthly: 182, achieved_mtd: 11, need: 171, today_target: 6.2, pace: 5.9 },
    tablets: { unit: 'count', monthly: 70, achieved_mtd: 0, need: 70, today_target: 8.2, pace: 2.4 },
    printing: { unit: 'dollars', monthly: 400, achieved_mtd: 25, need: 375, today_target: 13.1, pace: 12.9 },
  },
}

describe('which goal the store summary reports against', () => {
  it('offers every category on the axis, so a declared goal is choosable', () => {
    expect(summaryGoalOptions(AXIS).map(c => c.key))
      .toEqual(['activations', 'accessories', 'tablets', 'printing'])
  })

  it('names no category of its own: an axis of one declared goal offers exactly that', () => {
    const only: SummaryAxisCat[] = [{ key: 'drop_off', label: 'Drop Off', unit: 'count', source: 'declared' }]
    expect(summaryGoalOptions(only).map(c => c.key)).toEqual(['drop_off'])
    expect(defaultSummaryGoal(only)).toBe('drop_off')
  })

  it('defaults to the axis\'s first entry rather than a literal', () => {
    expect(defaultSummaryGoal(AXIS)).toBe('activations')
    expect(defaultSummaryGoal([])).toBe('')
  })

  it('reads the chosen goal\'s own figures off the row', () => {
    const c = storeGoalCells(STORE, 'tablets')
    expect(c).toEqual({ unit: 'count', monthly: 70, achieved: 0, need: 70, today: 8.2, pace: 2.4, known: true })
  })

  it('a goal this store has no figures for is UNKNOWN, never zero', () => {
    // A plausible-looking zero is the worst answer: it reads as "the store sold none".
    const c = storeGoalCells(STORE, 'accessories')
    expect(c.known).toBe(false)
    expect(c.monthly).toBeNull()
    expect(c.achieved).toBeNull()
  })

  it('a dollars goal keeps its unit, so the cell cannot print a count as money', () => {
    expect(storeGoalCells(STORE, 'printing').unit).toBe('dollars')
    expect(storeGoalCells(STORE, 'activations').unit).toBe('count')
  })
})

describe('what a rep cell holds for a goal', () => {
  const MTD: RepMtdRow = { rep: 'Mailk', activations: 4, upgrades: 2, accessories: 310.5 }
  const GOAL: RepGoalRow = { rep: 'Mailk', share: 0.44, scheduled_hours: 214, basis: 'measured',
                             targets: { activations: 80, tablets: 31, printing: 176 } }

  it('shows the achieved figure where the payload answers it, beside the rep\'s own goal', () => {
    expect(repGoalCell('activations', MTD, GOAL))
      .toEqual({ achieved: 4, goal: 80, achievedKnown: true })
  })

  it('shows the GOAL ALONE for a category the per-rep payload does not answer', () => {
    // This is the whole of "neither it gives the employee target": the rep's tablets goal (31) was
    // computed and sent, and the table had no column able to print it because no rep ACHIEVED
    // figure for tablets exists yet.
    expect(repGoalCell('tablets', MTD, GOAL))
      .toEqual({ achieved: null, goal: 31, achievedKnown: false })
  })

  it('a rep whose share could not be measured gets a NULL goal, never a goal of zero', () => {
    const unmeasured: RepGoalRow = { rep: 'Ghost', share: null, scheduled_hours: null,
                                     basis: 'not_measured_no_person_hours', targets: { tablets: null } }
    expect(repGoalCell('tablets', { rep: 'Ghost' }, unmeasured))
      .toEqual({ achieved: null, goal: null, achievedKnown: false })
  })

  it('answers with no goal row at all rather than throwing', () => {
    expect(repGoalCell('tablets', MTD, undefined))
      .toEqual({ achieved: null, goal: null, achievedKnown: false })
  })

  it('a zero achieved figure is a real answer and stays zero', () => {
    expect(repGoalCell('upgrades', { rep: 'Mailk', upgrades: 0 }, GOAL))
      .toEqual({ achieved: 0, goal: null, achievedKnown: true })
  })
})
