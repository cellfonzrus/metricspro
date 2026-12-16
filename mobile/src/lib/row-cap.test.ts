// A LIST THAT SHOWS ONLY ITS TOP FEW MUST SAY SO (owner report 2026-12-16:
// "it shows rep all but i cannot scroll or pull up all reps").
//
// Executive MTD's rep list was `rows.slice(0, 8)` with no sentence and no way to open it, while the
// filter bar above it read "Rep · All" — so the screen said "every rep" and showed eight, and there
// was nothing to scroll because the other rows were never rendered. The same silent cut was on its
// store list and on the commission dashboard's top 12.
//
// These are the claims the fix has to keep: the count is the WHOLE list's, never the shown slice's;
// a list that fits is not described as cut; and the slice is the TOP of the order it was given,
// never a re-sort of its own.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import { describe, expect, it } from 'vitest'

import { capRows, moreLabel } from '@/lib/row-cap'

const rows = (n: number) => Array.from({ length: n }, (_, i) => ({ i }))

describe('what a capped list states about itself', () => {
  it('cuts to the cap and says how many there are in all', () => {
    const c = capRows(rows(236), 8, false)
    expect(c.shown).toHaveLength(8)
    expect(c.total).toBe(236)
    expect(c.hidden).toBe(228)
    expect(c.capped).toBe(true)
  })

  it('shows everything when asked to, and then claims nothing is hidden', () => {
    const c = capRows(rows(236), 8, true)
    expect(c.shown).toHaveLength(236)
    expect(c.hidden).toBe(0)
    expect(c.capped).toBe(false)
    expect(c.total).toBe(236)        // ★ the count is the LIST's, not the slice's
  })

  it('does not describe a list that fits as cut', () => {
    const c = capRows(rows(5), 8, false)
    expect(c.shown).toHaveLength(5)
    expect(c.capped).toBe(false)
    expect(c.hidden).toBe(0)
  })

  it('treats exactly the cap as fitting', () => {
    expect(capRows(rows(8), 8, false).capped).toBe(false)
  })

  it('keeps the TOP of the order it was given, and never re-sorts', () => {
    const ordered = [{ i: 9 }, { i: 7 }, { i: 3 }, { i: 1 }]
    expect(capRows(ordered, 2, false).shown).toEqual([{ i: 9 }, { i: 7 }])
  })

  it('survives an absent list rather than throwing on a slow first paint', () => {
    expect(capRows(null, 8, false)).toEqual({ shown: [], total: 0, hidden: 0, capped: false, cap: 8 })
    expect(capRows(undefined, 8, true).shown).toEqual([])
  })
})

describe('the sentence the reader is given', () => {
  it('names what is hidden and what the list is of', () => {
    expect(moreLabel(capRows(rows(236), 8, false), 'reps')).toBe('Show all 236 reps')
  })

  it('offers the way back once everything is open', () => {
    expect(moreLabel(capRows(rows(236), 8, true), 'reps')).toBe('Show top 8 reps')
  })

  it('says nothing at all when there is nothing hidden and nothing opened', () => {
    expect(moreLabel(capRows(rows(5), 8, false), 'reps')).toBeNull()
  })
})

// ──────────────────────────────────────────────────────────────────────────────────────────────────
// §SWEEP — no dashboard cuts a row list for itself again.
//
// This is the "lock it so it cannot un-wire" half. A raw `.slice(0, N)` over a report's rows is the
// exact shape the owner reported, so the sweep fails the build if one reappears on a dashboard that
// lists stores, reps or companies. The excuses are declared BY FILE with a reason and must not go
// stale: a file listed here that no longer slices fails too, so the list can only shrink.
// ──────────────────────────────────────────────────────────────────────────────────────────────────
import { readdirSync } from 'node:fs'

/** Dashboards whose `.slice(0, N)` is NOT a cut report list. Each reason is the whole excuse. */
const EXCUSED: Record<string, string> = {
  // "My performance" is one person's own screen: the phone-priority list and the next few shifts are
  // deliberately short reminders, not an answer to "how did everyone do". Nobody is hidden by them.
  'me.tsx': 'a single rep\'s own reminders, not a list of people or stores',
}

describe('§SWEEP a dashboard may not cut a row list silently', () => {
  const dir = join(process.cwd(), 'app/(app)/dashboards')
  const files = readdirSync(dir).filter((f) => f.endsWith('.tsx'))
  const SLICE = /\.slice\(\s*0\s*,\s*\d+\s*\)/

  it('reads the dashboards at all — a sweep over nothing proves nothing', () => {
    expect(files.length).toBeGreaterThan(4)
    expect(files).toContain('exec-mtd.tsx')
    expect(files).toContain('commission.tsx')
  })

  it('finds no raw top-N cut outside the declared excuses', () => {
    const offenders = files.filter((f) =>
      !EXCUSED[f] && SLICE.test(readFileSync(join(dir, f), 'utf8')))
    expect(offenders).toEqual([])
  })

  it('keeps every excuse honest — one that no longer slices must be removed', () => {
    const stale = Object.keys(EXCUSED).filter((f) =>
      !files.includes(f) || !SLICE.test(readFileSync(join(dir, f), 'utf8')))
    expect(stale).toEqual([])
  })

  it('has both reported screens reading the one home', () => {
    for (const f of ['exec-mtd.tsx', 'commission.tsx']) {
      const t = readFileSync(join(dir, f), 'utf8')
      expect(t).toMatch(/capRows\(/)
      expect(t).toMatch(/moreLabel\(/)
      expect(t).toMatch(/ShowAll/)
    }
  })

  it('CONTROL — the sweep really does catch a raw cut', () => {
    expect(SLICE.test('const top = rows.slice(0, 12)')).toBe(true)
    expect(SLICE.test('const c = capRows(rows, 12, allReps)')).toBe(false)
  })
})
