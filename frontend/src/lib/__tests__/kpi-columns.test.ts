// THE KPI TABLE SHOWS THE KPIs THE TENANT DECLARED (index §COMMCALC-135).
//
// THE REPORTED DEFECT, owner 2026-12-17: the KPI Metrics "By Rep" table did not show trade-ins, and
// could not have, whatever the tenant declared — its columns came from a seven-entry array typed into
// `commcalc/kpi/page.tsx` with ATU / Protect / Carrier App / BYOD / Family Plan / 3MR / AAL spelled
// out by hand, each with its own `repKey` and target config column. Measured the same day: the
// December advocate report carries the figures (76 trade-ins over 36 advocates, house org) and the
// pay engine already scores `tradein`. The surface was the only thing that could not say so.
//
// The STORE half of this very page had the same defect fixed in November (§COMMCALC-60, where a
// `storeKey` map was the fourth home of "which column is which metric"). The rep half kept its copy.
//
// `repKpiColumns` is the one derivation, and it is PURE, so the page cannot grow a second idea of
// which KPIs exist. `harness_dlar_metric_catalog.py` §D fails the build if the hand-typed array
// returns.
import { describe, expect, it } from 'vitest'
import { formatKpiValue, kpiTargetLabel, repKpiColumns, type KpiDefinition } from '../kpi-columns'

function def(over: Partial<KpiDefinition> = {}): KpiDefinition {
  return {
    metric_key: 'atu', label: 'ATU %', payout_config_col: 'kpi_atu_target',
    target_default: 55, kind: 'rate', grain: 'rep', auto_fed: true, effective_from: null,
    ...over,
  }
}

describe('repKpiColumns', () => {
  it('is the declared set, in the order the tenant declared it', () => {
    const cols = repKpiColumns({
      scored: [def(), def({ metric_key: 'protect', label: 'Protect %', payout_config_col: 'kpi_protect_target', target_default: 80 })],
      pending: [],
    }, {})
    expect(cols.map(c => c.key)).toEqual(['atu', 'protect'])
    expect(cols.map(c => c.label)).toEqual(['ATU %', 'Protect %'])
  })

  it('shows a metric declared for a later month, and marks it not yet scored', () => {
    // The owner ruled trade-ins scored "effective January" while December's figures were already
    // landing. Dropping the column is what hid the figure; scoring it would move December's pay.
    const cols = repKpiColumns({
      scored: [def()],
      pending: [def({ metric_key: 'tradein', label: 'Trade-Ins', kind: 'count', target_default: 3, effective_from: 'January 2027' })],
    }, {})
    expect(cols.map(c => c.key)).toEqual(['atu', 'tradein'])
    expect(cols[0].scored).toBe(true)
    expect(cols[1].scored).toBe(false)
    expect(cols[1].effectiveFrom).toBe('January 2027')
  })

  it('takes the target from this period config, falling back to the declared default', () => {
    const cols = repKpiColumns({ scored: [def({ target_default: 55 })], pending: [] }, { kpi_atu_target: 62 })
    expect(cols[0].target).toBe(62)
    const noCfg = repKpiColumns({ scored: [def({ target_default: 55 })], pending: [] }, {})
    expect(noCfg[0].target).toBe(55)
  })

  it('treats a zero target as a target, not as absent', () => {
    // `Number(x) || default` is the bug this replaces: a deliberate 0 read as "unset".
    const cols = repKpiColumns({ scored: [def({ target_default: 55 })], pending: [] }, { kpi_atu_target: 0 })
    expect(cols[0].target).toBe(0)
  })

  it('has no target when neither the config nor the declaration gives one', () => {
    const cols = repKpiColumns({ scored: [def({ target_default: null, payout_config_col: null })], pending: [] }, {})
    expect(cols[0].target).toBeNull()
  })

  it('carries whether anything feeds the metric, so the surface can say nobody does', () => {
    // MEASURED 2026-12-17: the owner's `trade_in` row matched no feed column and every rep read
    // no_data. A column of dashes is not an answer; "nothing feeds this yet" is.
    const cols = repKpiColumns({ scored: [def({ metric_key: 'trade_in', auto_fed: false, kind: null })], pending: [] }, {})
    expect(cols[0].autoFed).toBe(false)
  })

  it('survives a backend that has not been redeployed yet', () => {
    expect(repKpiColumns(null, {})).toEqual([])
    expect(repKpiColumns({ scored: [], pending: [] }, {})).toEqual([])
    expect(repKpiColumns({ scored: [{ metric_key: 'x' } as KpiDefinition], pending: [] }, {})[0].label).toBe('x')
  })

  it('never offers the same metric twice, whatever the backend sent', () => {
    const cols = repKpiColumns({ scored: [def()], pending: [def()] }, {})
    expect(cols.map(c => c.key)).toEqual(['atu'])
  })
})

describe('formatting follows the declared unit, not the surface', () => {
  it('prints a rate as a percentage and a count as a count', () => {
    expect(formatKpiValue(70.63, 'rate')).toBe('70.6%')
    expect(formatKpiValue(3, 'count')).toBe('3')
    expect(formatKpiValue(3.5, 'count')).toBe('3.5')
  })

  it('says nothing about the unit of a metric with no declared kind', () => {
    // A tenant's hand-entered figure is whatever they typed. Printing '5.0%' on a count is how
    // LuxeLink's `acts` and `quota` have been rendering for months.
    expect(formatKpiValue(5, null)).toBe('5')
  })

  it('leaves an absent measurement absent', () => {
    expect(formatKpiValue(undefined, 'rate')).toBeNull()
    expect(formatKpiValue(null, 'count')).toBeNull()
    expect(formatKpiValue(NaN, 'rate')).toBeNull()
  })

  it('labels the target in the metric’s own unit', () => {
    expect(kpiTargetLabel(55, 'rate')).toBe('target 55%')
    expect(kpiTargetLabel(3, 'count')).toBe('target 3')
    expect(kpiTargetLabel(null, 'rate')).toBeNull()
  })
})
