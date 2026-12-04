/**
 * §CORE-69 — A CARRIER IS A KIND OF TENANT YOU CAN DECIDE ABOUT, in the SAME grid as the categories.
 *
 * OWNER (2026-12-04): *"in teh super admin when setting up teh tenants individually for the specifica
 * carrier, we should have perminssions liekwe set up 2 categories as wireless and ups it shoudl also
 * have verizon , boost cricket, total and whatever the user adds to allow them the reports or uploads
 * they need or even reporting , make it like we did for roles / config and ups and wireless"*.
 *
 * THE CLASS. "Which subjects can a scope name, and what does an EMPTY scope mean?" was answered in
 * four places that agreed only by luck: `kindApplies`'s three inline clauses (POS, carrier, business
 * type), `moduleOn`, `givenToEveryType` and the backend's `module_applies`. The carrier axis the owner
 * asks for is a FIFTH subject of the same question, so it is wired to the one home rather than copied:
 * `carrier-scope.scopedTo` is now that home and `kindApplies` dereferences it.
 *
 * What this pins:
 *   §SCOPE  the one rule — empty means every subject, and an UNKNOWN subject narrows, never widens
 *   §VOCAB  the carrier vocabulary is DERIVED (every code a tenant declares ∪ every code a kind
 *           names), so a carrier the super admin adds to any company becomes a column by itself
 *   §FOLD   one state per (report kind, category, carrier) cell, both axes answered
 *   §WRITE  the toggle mirrors the module writer: excluding from "every" lists the others, and a
 *           scope that comes to cover every carrier collapses back to "every carrier"
 *   §GENERIC collapsing to "every carrier" turns a kind GENERIC, which a no-carrier category then
 *           does not get — the surface must be able to say so before the tick, never after
 */
import { describe, it, expect } from 'vitest'
import { scopedTo, kindApplies } from '@/lib/carrier-scope'
import {
  carrierSubjects, reportCellState, toggleScope, collapseTurnsGeneric,
  REASON_ON, REASON_OTHER_CARRIER, REASON_OTHER_TYPE,
} from '@/lib/tenant-type-surface'

const TYPE_A = 'type_a'          // a category that runs carriers
const TYPE_B = 'type_b'          // a category that runs none
const CAR_1 = 'car_one'
const CAR_2 = 'car_two'

const kind = (over: Record<string, unknown> = {}) => ({
  key: 'k', applies_to_pos: [], applies_to_carrier: [], applies_to_vertical: [], ...over,
})

// ── §SCOPE one rule for "what does an empty scope mean" ───────────────────────────────────────────
describe('§SCOPE scopedTo is the one home of the empty-means-every rule', () => {
  it('an empty or absent list is every subject', () => {
    expect(scopedTo([], CAR_1)).toBe(true)
    expect(scopedTo(undefined, CAR_1)).toBe(true)
  })

  it('a listed subject is in scope and an unlisted one is not', () => {
    expect(scopedTo([CAR_1], CAR_1)).toBe(true)
    expect(scopedTo([CAR_1], CAR_2)).toBe(false)
  })

  it('an UNKNOWN subject narrows rather than widens — the honest-degradation rule', () => {
    expect(scopedTo([CAR_1], '')).toBe(false)
    expect(scopedTo([], '')).toBe(true)      // nothing is claimed, so nothing is withheld
  })

  it('blank entries in the list do not make a scope look declared', () => {
    expect(scopedTo(['', '  '], CAR_1)).toBe(true)
  })

  it('kindApplies still answers as before, now through the one home', () => {
    const decl = { pos: [], carriers: [CAR_1], vertical: TYPE_A, uses_carriers: true }
    expect(kindApplies(kind({ applies_to_carrier: [CAR_1] }), decl)).toBe(true)
    expect(kindApplies(kind({ applies_to_carrier: [CAR_2] }), decl)).toBe(false)
    expect(kindApplies(kind({ applies_to_vertical: [TYPE_B] }), decl)).toBe(false)
  })
})

// ── §VOCAB the carrier columns are derived, so "whatever the user adds" needs no second list ──────
describe('§VOCAB the carrier vocabulary is derived', () => {
  it('a carrier a company declares becomes a subject even if no kind names it', () => {
    const subs = carrierSubjects([], [{ code: CAR_2, name: 'Car Two' }])
    expect(subs.map(s => s.key)).toEqual([CAR_2])
    expect(subs[0].label).toBe('Car Two')
  })

  it('a carrier a kind is scoped to becomes a subject even if no company declares it', () => {
    const subs = carrierSubjects([kind({ applies_to_carrier: [CAR_1] })], [])
    expect(subs.map(s => s.key)).toEqual([CAR_1])
  })

  it('the two sources are folded, de-duplicated and ordered, and say how many companies declare each', () => {
    const subs = carrierSubjects(
      [kind({ key: 'a', applies_to_carrier: [CAR_1] })],
      [{ code: CAR_1, name: 'Car One' }, { code: CAR_1, name: 'Car One' }, { code: CAR_2, name: null }],
    )
    expect(subs.map(s => s.key)).toEqual([CAR_1, CAR_2])
    expect(subs.find(s => s.key === CAR_1)!.declared_by).toBe(2)
    expect(subs.find(s => s.key === CAR_2)!.declared_by).toBe(1)
  })

  it('a row with neither a code nor a name is not a subject', () => {
    expect(carrierSubjects([], [{ code: null, name: null }])).toEqual([])
  })

  it('a carrier row with no code falls back to its NAME, as the declaration reader does', () => {
    const subs = carrierSubjects([], [{ code: null, name: 'Car Two' }])
    expect(subs.map(s => s.key)).toEqual(['car-two'])
  })
})

// ── §FOLD one state per cell, both axes answered ──────────────────────────────────────────────────
describe('§FOLD one state for one report kind, one category and one carrier', () => {
  it('a kind scoped to nothing is on for every cell', () => {
    expect(reportCellState(kind(), TYPE_A, CAR_1).on).toBe(true)
    expect(reportCellState(kind(), TYPE_A, CAR_1).reason).toBe(REASON_ON)
  })

  it('the CARRIER axis decides first and says so', () => {
    const s = reportCellState(kind({ applies_to_carrier: [CAR_1] }), TYPE_A, CAR_2)
    expect(s.on).toBe(false)
    expect(s.reason).toBe(REASON_OTHER_CARRIER)
  })

  it('the CATEGORY axis is answered too, and is distinguishable from the carrier one', () => {
    const s = reportCellState(kind({ applies_to_vertical: [TYPE_A] }), TYPE_B, CAR_1)
    expect(s.on).toBe(false)
    expect(s.reason).toBe(REASON_OTHER_TYPE)
  })

  it("one carrier's answer is never another's — the defect class this work closes", () => {
    const k = kind({ applies_to_carrier: [CAR_1] })
    expect(reportCellState(k, TYPE_A, CAR_1).on).toBe(true)
    expect(reportCellState(k, TYPE_A, CAR_2).on).toBe(false)
  })

  it('a cell with no carrier asked about still answers the category axis', () => {
    expect(reportCellState(kind({ applies_to_carrier: [CAR_1] }), TYPE_A, '').on).toBe(false)
  })
})

// ── §WRITE the toggle is the module writer's rule, one home for both axes ─────────────────────────
describe('§WRITE toggling one carrier moves that carrier only', () => {
  const ALL = [CAR_1, CAR_2]

  it('excluding one carrier from "every carrier" lists the others explicitly', () => {
    expect(toggleScope([], CAR_2, false, ALL)).toEqual([CAR_1])
  })

  it('a scope that comes to cover every carrier collapses back to "every carrier"', () => {
    expect(toggleScope([CAR_1], CAR_2, true, ALL)).toEqual([])
  })

  it('including a carrier already covered by "every" changes nothing', () => {
    expect(toggleScope([], CAR_1, true, ALL)).toEqual([])
  })

  it('excluding the last named carrier leaves a scope that names nobody, not "every carrier"', () => {
    expect(toggleScope([CAR_1], CAR_1, false, ALL)).toEqual([])
  })

  it('the other carrier is untouched by a write for one', () => {
    const next = toggleScope([CAR_1, CAR_2], CAR_2, false, ALL)
    expect(next).toEqual([CAR_1])
  })
})

// ── §GENERIC the consequence of collapsing, said BEFORE the tick ──────────────────────────────────
describe('§GENERIC collapsing to every carrier turns a kind generic', () => {
  it('a kind that would collapse to every carrier AND names no category becomes generic', () => {
    expect(collapseTurnsGeneric(kind({ applies_to_carrier: [CAR_1] }), CAR_2, [CAR_1, CAR_2])).toBe(true)
  })

  it('a kind that still names a category does not become generic', () => {
    const k = kind({ applies_to_carrier: [CAR_1], applies_to_vertical: [TYPE_A] })
    expect(collapseTurnsGeneric(k, CAR_2, [CAR_1, CAR_2])).toBe(false)
  })

  it('a tick that does not collapse the scope is not a generic change', () => {
    expect(collapseTurnsGeneric(kind({ applies_to_carrier: [CAR_1] }), CAR_2, [CAR_1, CAR_2, 'car_three'])).toBe(false)
  })

  it('a kind that is ALREADY generic is not reported as turning generic', () => {
    expect(collapseTurnsGeneric(kind(), CAR_1, [CAR_1, CAR_2])).toBe(false)
  })
})
