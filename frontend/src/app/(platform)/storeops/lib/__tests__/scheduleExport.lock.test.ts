// THE LOCK for the printed schedule (owner directive 2026-09-20: *"a design fix ships with a check
// that FAILS THE BUILD if a caller stops dereferencing the shared fact, or if a second copy
// appears"*). Index §STOREOPS-13.
//
// Two facts are locked here, both of which have already been wrong once:
//
//   1. THE PRINTED LINE IS A PERSON, never a store-day cell holding a list of names. That is the
//      illegible form the owner reported on 2026-11-26, and it comes back the moment somebody puts
//      a name into a day cell again "so you can see who it is".
//   3. "WHO WORKS THIS WEEK" HAS ONE HOME, AND THE EXPORT CANNOT ANSWER IT ALONE. The by-employee
//      view listed the whole filtered ROSTER, scheduled or not, so the printed week was mostly blank
//      rows (owner 2026-12-07). The narrowing lives in `scheduledEmployees`; the page dereferences
//      it instead of filtering itself, and `showAllEmployees` is a REQUIRED input so a caller cannot
//      get a list without saying which one it asked for.
//   2. "HOW LONG IS THIS SHIFT" HAS ONE HOME. The schedule grid had its own `hoursBetween` /
//      `shiftHrs` while the export totalled `scheduled_hours || 0` — two answers, so an overnight
//      shift read one way on screen and another in the emailed PDF. The page now dereferences
//      `scheduleExport.shiftHours`; this fails if it stops, or if a second copy of the arithmetic
//      appears anywhere under the storeops screens.
//
// Source-reading is deliberate: a behavioural test cannot see a copy that is merely EQUAL today.
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { buildScheduleExport, scheduleLines, type ScheduleExportInput } from '../scheduleExport'

const HOME = 'src/app/(platform)/storeops/lib/scheduleExport.ts'
const PAGE = 'src/app/(platform)/storeops/schedule/page.tsx'
const src = (p: string) => readFileSync(p, 'utf8')
// Comment lines carry the words on purpose (they explain the defect), so a lock reads CODE only.
const code = (p: string) => src(p)
  .split('\n')
  .filter(l => { const t = l.trim(); return t && !t.startsWith('//') && !t.startsWith('*') && !t.startsWith('/*') })
  .join('\n')

describe('lock 1 — the printed line is a person, not a grid cell', () => {
  // A full week, three people at one store, every day occupied — the exact shape that produced the
  // 127-hour unreadable row.
  const week = ['2026-11-23', '2026-11-24', '2026-11-25', '2026-11-26', '2026-11-27', '2026-11-28', '2026-11-29']
  const names = ['Aaa Person', 'Bbb Person', 'Ccc Person']
  const input: ScheduleExportInput = {
    view: 'store', weekStartLabel: 'November 23, 2026', weekStartIso: '2026-11-23',
    weekDates: week.map((iso, i) => ({ iso, dow: 'Mon', md: `11/${23 + i}` })),
    filterMarkets: [], filteredStores: [{ store_code: 'ST-1' }], filteredEmps: [], showAllEmployees: true,
    shifts: week.flatMap(d => names.map(n => ({
      employee_name: n, store_code: 'ST-1', shift_date: d,
      start_time: '09:00', end_time: '17:00', scheduled_hours: 8,
    }))),
  }

  it('no day cell ever contains a person’s name', () => {
    for (const line of scheduleLines(input))
      for (const cell of line.cells)
        for (const n of names) expect(cell).not.toContain(n)
  })

  it('no day cell ever contains a list separator', () => {
    for (const line of scheduleLines(input))
      for (const cell of line.cells) expect(cell).not.toMatch(/[;,]/)
  })

  it('a person’s line never carries another person’s hours', () => {
    const lines = scheduleLines(input)
    expect(lines).toHaveLength(names.length)
    for (const l of lines) expect(l.totalHours).toBeCloseTo(7 * 8)   // their own week, not 3 × that
  })

  it('the hours column sits beside the name and nothing trails the last day', () => {
    // The owner asked twice: hours NEXT TO THE NAME (2026-11-26), and no figure after the last time
    // column (2026-11-26, of the week of 11/30). Both are the same column, and this pins it.
    const headers = buildScheduleExport(input).sheets[0].columns.map(c => c.header)
    expect(headers[2]).toBe('Hrs')
    expect(headers[headers.length - 1]).toBe('Mon 11/29')
    expect(headers.filter(h => /hrs|hour|total/i.test(h))).toEqual(['Hrs'])
  })

  it('the builder never renders a name into a cell (the source cannot do it)', () => {
    // The old line was `.map(s => \`${isStore ? s.employee_name : s.store_code} ${s.start_time}…\`)`.
    // A day cell is times only, so no cell template may mention a name or a store at all.
    const cellTemplates = code(HOME).match(/`[^`]*start_time[^`]*`/g) || []
    expect(cellTemplates.length).toBeGreaterThan(0)
    for (const t of cellTemplates) {
      expect(t).not.toContain('employee_name')
      expect(t).not.toContain('store_code')
    }
  })
})

describe('lock 2 — "how long is this shift" has one home', () => {
  it('the schedule page defines no hours arithmetic of its own', () => {
    const page = code(PAGE)
    expect(page).not.toMatch(/function\s+hoursBetween/)
    expect(page).not.toMatch(/function\s+shiftHrs/)
    expect(page).not.toContain('scheduled_hours || 0')
    expect(page).not.toContain('24 * 60')            // the overnight wrap, in its only home
  })

  it('the schedule page dereferences the home instead', () => {
    expect(code(PAGE)).toMatch(/import\s*\{[^}]*\bshiftHours\b[^}]*\}\s*from\s*'\.\.\/lib\/scheduleExport'/)
  })

  it('the export totals through the home, never through the stored column', () => {
    const home = code(HOME)
    expect(home).toContain('shiftHours(s)')
    // `scheduled_hours` may appear exactly three times in code: the row type, the `shiftHours`
    // parameter type, and the documented fallback inside `shiftHours` itself. A fourth is a second
    // answer to the question.
    expect((home.match(/scheduled_hours/g) || []).length).toBe(3)
  })
})

describe('lock 3 — "who works this week" has one home and one switch', () => {
  const week = ['2026-12-07', '2026-12-08', '2026-12-09', '2026-12-10', '2026-12-11', '2026-12-12', '2026-12-13']
  const base = (showAllEmployees: boolean): ScheduleExportInput => ({
    view: 'employee', weekStartLabel: 'December 7, 2026', weekStartIso: '2026-12-07',
    weekDates: week.map((iso, i) => ({ iso, dow: 'Mon', md: `12/${7 + i}` })),
    filterMarkets: [], filteredStores: [], showAllEmployees,
    filteredEmps: [{ name: 'Works Person' }, { name: 'Idle Person' }],
    shifts: [{
      employee_name: 'Works Person', store_code: 'ST-1', shift_date: '2026-12-07',
      start_time: '09:00', end_time: '17:00', scheduled_hours: 8,
    }],
  })

  it('an unscheduled person never reaches the printed document by default', () => {
    expect(JSON.stringify(scheduleLines(base(false)))).not.toContain('Idle Person')
  })

  it('the switch is the ONLY thing that brings them back', () => {
    expect(JSON.stringify(scheduleLines(base(true)))).toContain('Idle Person')
  })

  it('the document says which list it is, so a PDF reader can tell', () => {
    expect(buildScheduleExport(base(false)).subtitle).toContain('scheduled only')
    expect(buildScheduleExport(base(true)).subtitle).toContain('all employees')
  })

  it('the narrowing is in the home, not in the page', () => {
    // A page that filters its own roster is a second copy: the export would keep printing the blank
    // rows while the screen stopped showing them, which is exactly the §STOREOPS-13 sibling defect.
    const page = code(PAGE)
    expect(page).toMatch(/\bscheduledEmployees\(/)
    expect(page).not.toMatch(/filteredEmps\s*\.filter\(/)
    expect(page).not.toMatch(/shifts\.some\(/)
    // and it must hand the builder the UNNARROWED list plus the switch
    expect(page).toContain('showAllEmployees: showAllEmps')
    expect(page).toMatch(/filteredEmps:\s*filteredEmps\.map/)
  })

  it('"is this shift theirs" is not re-asked anywhere on the page', () => {
    const page = code(PAGE)
    expect(page).toMatch(/\bisEmployeeShift\(/)
    expect(page).not.toMatch(/s\.employee_name\s*===\s*r\.name/)
  })

  it('the switch exists on the screen, and only in the by-employee view', () => {
    const page = code(PAGE)
    expect(page).toContain('Show all employees')
    expect(page).toMatch(/view === 'employee' && \(/)
    expect(page).toMatch(/setShowAllEmps/)
  })

  it('showAllEmployees cannot acquire a default — a caller must say which list it wants', () => {
    const home = code(HOME)
    expect(home).toMatch(/showAllEmployees:\s*boolean\b/)
    expect(home).not.toMatch(/showAllEmployees\s*\?\?/)
    expect(home).not.toMatch(/showAllEmployees\s*=\s*(true|false)/)
    expect(home).not.toMatch(/showAllEmployees\?:/)
  })

  it('the by-store view is untouched by the switch', () => {
    const store: ScheduleExportInput = {
      ...base(false), view: 'store', filteredStores: [{ store_code: 'ST-2' }],
    }
    const lines = scheduleLines(store)
    expect(lines.some(l => l.store === 'ST-2')).toBe(true)
  })
})
