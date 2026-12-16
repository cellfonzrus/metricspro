import { describe, it, expect } from 'vitest'
import { hasDataGrant, DATA_GRANTS, SCOPE_IS_NEVER_A_GRANT, FINANCE_GRANTS } from '@/lib/rbac'

// ★ AN UNGRANTED READER MUST SEE NO AFFORDANCE AT ALL ★ (owner directive 2026-12-16, §STOREOPS-21)
//
// *"only admin can drill down, the others do not even have the option to click so they feel they are
// missing out - it shoulud not give them a message that they are not allowed - gate them out as
// defualt but add option in roles to change"*.
//
// These assert the DECISION, which is `hasDataGrant(permissions, 'salary_drilldown')`;
// `SalaryDrillLink` renders its children and nothing else when it is false, so a false here IS the
// absent affordance. RED FIRST: the key did not exist.

const KEY = 'salary_drilldown'

describe('the salary drill-down permission', () => {
  it('is registered so an admin can tick it on a role', () => {
    // A key closed with no way to grant it locks everyone out for good (§CORE-48).
    expect(DATA_GRANTS.map(g => g.key)).toContain(KEY)
  })

  it('is default-closed: an ordinary role is not offered the click', () => {
    expect(hasDataGrant({ modules: { commcalc: true }, scope: 'store' } as never, KEY)).toBe(false)
    expect(hasDataGrant({} as never, KEY)).toBe(false)
  })

  it('is NOT opened by a company-wide reporting scope', () => {
    // A scope says WHOSE numbers, a grant says WHICH numbers (§CORE-80/§CORE-83).
    expect(SCOPE_IS_NEVER_A_GRANT).toContain(KEY)
    expect(hasDataGrant({ scope: 'all' } as never, KEY)).toBe(false)
  })

  it('is NOT opened by holding the books', () => {
    // Reading a store's wages line and reading your colleagues' pay are two permissions.
    expect(hasDataGrant({ data: { finance_statements: true }, scope: 'market' } as never, KEY))
      .toBe(false)
    expect(FINANCE_GRANTS).not.toContain(KEY)
  })

  it('opens for an administrator, and for a role an admin ticked it on', () => {
    expect(hasDataGrant({ modules: { admin: true } } as never, KEY)).toBe(true)
    expect(hasDataGrant({ data: { [KEY]: true }, scope: 'store' } as never, KEY)).toBe(true)
    expect(hasDataGrant({ modules: { [KEY]: true }, scope: 'store' } as never, KEY)).toBe(true)
  })

  it('an UNTICKED box is a refusal, not an absence', () => {
    expect(hasDataGrant({ data: { [KEY]: false }, scope: 'all' } as never, KEY)).toBe(false)
  })
})
