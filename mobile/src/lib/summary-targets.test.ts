// THE APP'S HALF OF §COMMCALC-126 — total boxes and how far from target on Executive MTD.
//
// Two claims, and the second is the one that matters:
//
//   1. the rules behave the same as the web report's (a null stays a null, a row finds its own goal,
//      an undeclared box vocabulary is never printed as 0);
//   2. ★ the app's copy of those rules IS the web's, character for character ★ — `mobile/` is a
//      separate npm package with its own bundler and no monorepo resolution against `frontend/`, so
//      the module exists twice. That is the same excuse `mobile/src/lib/auth-copy.ts` carries
//      (§CORE-77), and it is only acceptable with a gate that fails the build the moment the two
//      drift, which is what §PARITY below is.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import { describe, expect, it } from 'vitest'

import {
  DECLARED,
  boxDeclarationFitsNothing,
  boxValue,
  boxesAreDeclared,
  targetCell,
  type BoxVocabulary,
  type TargetsPayload,
} from '@/lib/summary-targets'

const PERIOD = 'December 2026'
const cell = (goal: number | null, achieved: number | null, need: number | null) =>
  ({ goal, achieved, need })

// The shape `GET /commcalc/exec-mtd/{period}/targets` serves. The store appears under BOTH the
// roster spelling and the feed spelling, and the person under both declared aliases, because the
// SERVER bound them — the app never guesses that two strings are one row.
const TGT: TargetsPayload = {
  period: PERIOD,
  categories: ['activations', 'accessories'],
  units: { activations: 'count', accessories: 'dollars' },
  totals: { activations: cell(120, 44, 76), accessories: cell(9000, 3100, 5900) },
  by_store: {
    '1 S 60TH ST, PHILADELPHIA': { activations: cell(50, 3, 47), accessories: cell(4000, 900, 3100) },
    '1 S 60TH STREET': { activations: cell(50, 3, 47), accessories: cell(4000, 900, 3100) },
  },
  by_employee: {
    ANA: { activations: cell(30, 12, 18), accessories: cell(2400, 300, 2100), basis: 'scheduled_hours' },
    'ANA R': { activations: cell(30, 12, 18), accessories: cell(2400, 300, 2100), basis: 'scheduled_hours' },
    BEN: { activations: cell(null, null, null), accessories: cell(null, null, null),
           basis: 'not_measured_no_person_hours' },
  },
}

describe('a row finds its own goal', () => {
  it('reads a store row by its roster spelling', () => {
    expect(targetCell(TGT, 'store', '1 S 60th St, Philadelphia', 'activations', PERIOD))
      .toEqual(cell(50, 3, 47))
  })

  it('reads the SAME goal under the feed spelling the server bound', () => {
    expect(targetCell(TGT, 'store', '1 S 60TH Street', 'activations', PERIOD)?.need).toBe(47)
  })

  it('reads the TOTAL row off the company roll-up, on either tab', () => {
    expect(targetCell(TGT, 'store', 'TOTAL', 'activations', PERIOD)?.need).toBe(76)
    expect(targetCell(TGT, 'employee', 'Total', 'accessories', PERIOD)?.need).toBe(5900)
  })

  it('picks the book from the LABEL KEY, never the tab on screen', () => {
    expect(targetCell(TGT, 'employee', 'Ana', 'activations', PERIOD)?.goal).toBe(30)
    // A store label looked up in the people book is nobody's goal.
    expect(targetCell(TGT, 'employee', '1 S 60th St, Philadelphia', 'activations', PERIOD)).toBeNull()
    expect(targetCell(TGT, 'store', 'Ana', 'activations', PERIOD)).toBeNull()
  })

  it('finds a person under either of their declared aliases', () => {
    expect(targetCell(TGT, 'employee', 'Ana R', 'accessories', PERIOD)?.need).toBe(2100)
  })
})

describe('a null is a null', () => {
  it('has nothing to state before the goals arrive', () => {
    expect(targetCell(null, 'store', 'Anything', 'activations', PERIOD)).toBeNull()
    expect(targetCell(undefined, 'store', 'Anything', 'activations', PERIOD)).toBeNull()
  })

  it('states nothing for a row no goal was saved for', () => {
    expect(targetCell(TGT, 'store', 'A store nobody set a target for', 'activations', PERIOD)).toBeNull()
  })

  it('carries a measured ABSENCE rather than a goal of zero', () => {
    const ben = targetCell(TGT, 'employee', 'Ben', 'activations', PERIOD)
    expect(ben).toEqual(cell(null, null, null))
    expect(ben?.need).toBeNull()
  })

  it('ignores a payload for a month the reader has already left', () => {
    expect(targetCell(TGT, 'store', '1 S 60th St, Philadelphia', 'activations', 'November 2026'))
      .toBeNull()
  })

  it('states nothing for a blank label or a blank category', () => {
    expect(targetCell(TGT, 'store', '', 'activations', PERIOD)).toBeNull()
    expect(targetCell(TGT, 'store', '1 S 60th St, Philadelphia', '', PERIOD)).toBeNull()
  })

  it('does not mistake the basis sentence beside the cells for a cell', () => {
    expect(targetCell(TGT, 'employee', 'Ana', 'basis', PERIOD)).toBeNull()
  })
})

describe('an undeclared box vocabulary is never printed as a count', () => {
  const declared: BoxVocabulary = { basis: DECLARED, values: ['ANDROID - XP'], field: 'department', op: 'equals' }
  const none: BoxVocabulary = { basis: 'not_declared', values: [], message: 'No device departments are declared.' }

  it('prints the count when the company declared its own words', () => {
    expect(boxValue(declared, 7)).toBe(7)
    expect(boxValue(declared, 0)).toBe(0)       // a MEASURED zero is a figure
  })

  it('prints nothing at all when nothing was declared', () => {
    expect(boxesAreDeclared(none)).toBe(false)
    expect(boxValue(none, 0)).toBeNull()
    expect(boxValue(none, 14)).toBeNull()       // even a count is not ours to state on borrowed words
  })

  it('leaves an older server that reports no vocabulary unchanged', () => {
    expect(boxesAreDeclared(null)).toBe(true)
    expect(boxValue(undefined, 5)).toBe(5)
  })

  it('names a declaration that identified nothing on a month that HAD sales', () => {
    expect(boxDeclarationFitsNothing(declared, 0, 12)).toBe(true)
    expect(boxDeclarationFitsNothing(declared, 3, 12)).toBe(false)   // it is working
    expect(boxDeclarationFitsNothing(declared, 0, 0)).toBe(false)    // no sales is not a mapping fault
    expect(boxDeclarationFitsNothing(none, 0, 12)).toBe(false)       // "nothing declared" says it louder
  })
})

describe('§PARITY — the app and the web read ONE set of rules', () => {
  const here = readFileSync(join(process.cwd(), 'src/lib/summary-targets.ts'), 'utf8')
  const web = readFileSync(join(process.cwd(), '../frontend/src/lib/summary-targets.ts'), 'utf8')
  // Each file opens with its own banner naming the other; everything from the first exported type on
  // is the shared declaration and must agree byte for byte.
  const START = '/** One scope'
  const bodyOf = (t: string) => t.slice(t.indexOf(START))

  it('finds the shared declaration in both files', () => {
    expect(here.includes(START)).toBe(true)
    expect(web.includes(START)).toBe(true)
  })

  it('holds the two copies character for character identical', () => {
    expect(bodyOf(here)).toBe(bodyOf(web))
  })

  it('says in the app copy why the module exists twice, and names the gate', () => {
    expect(here).toMatch(/frontend\/src\/lib\/summary-targets\.ts/)
    expect(here).toMatch(/summary-targets\.test\.ts/)
  })
})
