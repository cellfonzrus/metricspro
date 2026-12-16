import React, { useState } from 'react'
import { RefreshControl, ScrollView, StyleSheet } from 'react-native'
import { useQuery } from '@tanstack/react-query'

import { useAuth } from '@/auth/AuthContext'
import { atLeast, scopeOf } from '@/lib/scope'
import { getExecMtd, getExecMtdTargets, getFilterOptions, type ExecRow } from '@/api/reports'
import { money, count } from '@/lib/format'
import { monthOf } from '@/lib/daterange'
import { boxDeclarationFitsNothing, boxValue, boxesAreDeclared, targetCell } from '@/lib/summary-targets'
import { Screen, Loading, ErrorView, EmptyState, Body } from '@/components/ui'
import { BarRow, Kpi, KpiGrid, SectionTitle, StatRow } from '@/components/dash'
import { FilterBar, defaultFilter, type FilterState } from '@/components/FilterBar'
import { colors, spacing } from '@/theme'

const rowLabel = (r: ExecRow) => r.label || r.employee || r.store || r.name || '—'

// Executive MTD — activations, total boxes and the full sales mix, by store and by rep. Filters
// (store / market / rep) and the date range are applied SERVER-SIDE by the exec-mtd endpoint; the
// period is the month the range ends in. Defaults to month-to-date.
//
// THE GOALS COME FROM A SECOND ENDPOINT (index §COMMCALC-126), for two reasons: serving them inside
// exec-mtd would recurse through the targets fold, and this way the counts paint while the goals
// are still loading. The counts narrow with the date range; a goal is a MONTH's figure and cannot,
// which is why the "to go" lines say so rather than implying otherwise. A row never guesses which
// goal is its own — the server bound every spelling of a store and every declared alias of a person
// to the same cell, and `targetCell` only looks a row up by its own label.
export default function ExecMtdScreen() {
  const { me } = useAuth()
  const allowed = atLeast(scopeOf(me), 'market')
  const [filter, setFilter] = useState<FilterState>(() => defaultFilter('month'))
  const period = monthOf(filter.range.to)

  const opts = useQuery({ queryKey: ['filter-options'], queryFn: getFilterOptions, enabled: allowed })
  const q = useQuery({
    queryKey: ['dash', 'exec-mtd', period, filter.range, filter.stores, filter.markets, filter.reps],
    queryFn: () => getExecMtd(period, {
      dateFrom: filter.range.from, dateTo: filter.range.to,
      stores: filter.stores, markets: filter.markets, reps: filter.reps,
    }),
    enabled: allowed,
  })
  // No date range in this key: the goals do not narrow with one, so re-fetching on a range change
  // would ask the server for the same answer.
  const tq = useQuery({
    queryKey: ['dash', 'exec-mtd-targets', period, filter.stores, filter.markets, filter.reps],
    queryFn: () => getExecMtdTargets(period, {
      stores: filter.stores, markets: filter.markets, reps: filter.reps,
    }),
    enabled: allowed,
  })

  if (!allowed) {
    return <Screen><EmptyState title="No access" subtitle="Executive MTD needs company-wide reporting access." /></Screen>
  }

  const total = q.data?.by_location?.total || {}
  const boxVocab = q.data?.box_vocabulary ?? null
  const totalBoxes = boxValue(boxVocab, total.boxes)
  // A target read that failed is DEGRADED, not zero: the goal lines stay away rather than claim
  // every store is on target.
  const tgt = tq.data && !tq.data.degraded ? tq.data : null
  const goalOf = (which: string, label: unknown, cat: string) => targetCell(tgt, which, label, cat, period)
  const toGo = (which: string, label: unknown, cat: string) => {
    const c = goalOf(which, label, cat)
    return c && c.need !== null && c.need !== undefined ? c.need : null
  }
  const storeRowsSeen = (q.data?.by_location?.rows || []).length
  // What rides beside a row's activation count: its own box count where the company declared a
  // vocabulary, and how many activations it still owes where a goal was saved for it. Each part is
  // left out rather than shown as a zero when there is nothing to state.
  const rightOf = (which: string, r: ExecRow) => {
    const b = boxValue(boxVocab, r.boxes)
    const gap = toGo(which, rowLabel(r), 'activations')
    const parts = [
      b === null ? null : `${count(b)} boxes`,
      gap === null ? null : `${count(gap)} to go`,
    ].filter((x): x is string => !!x)
    return parts.length ? parts.join('  ·  ') : undefined
  }
  const stores = (q.data?.by_location?.rows || []).slice()
    .sort((a, b) => (Number(b.total_activation) || 0) - (Number(a.total_activation) || 0)).slice(0, 8)
  const reps = (q.data?.by_employee?.rows || []).slice()
    .sort((a, b) => (Number(b.total_activation) || 0) - (Number(a.total_activation) || 0)).slice(0, 8)
  const maxStore = Math.max(1, ...stores.map((r) => Number(r.total_activation) || 0))
  const maxRep = Math.max(1, ...reps.map((r) => Number(r.total_activation) || 0))

  return (
    <Screen>
      <ScrollView
        contentContainerStyle={styles.c}
        refreshControl={<RefreshControl refreshing={q.isFetching} onRefresh={q.refetch} tintColor={colors.primary} />}
      >
        <FilterBar value={filter} onChange={setFilter} options={opts.data ?? null}
          show={{ date: true, stores: true, markets: true, reps: true }} />

        {q.isLoading ? (
          <Loading label="Loading Executive MTD…" />
        ) : q.isError ? (
          <ErrorView message={(q.error as Error)?.message || 'Could not load Executive MTD.'} onRetry={q.refetch} />
        ) : (
          <>
            <KpiGrid>
              <Kpi label="Activations" value={count(total.total_activation)} tone="good" />
              <Kpi label="Total boxes"
                value={totalBoxes === null ? '—' : count(totalBoxes)}
                sub={boxesAreDeclared(boxVocab) ? undefined : 'Not declared'} />
              <Kpi label="Sales" value={money(total.amount)} tone="info" />
              <Kpi label="Accessories" value={money(total.acc_sales)} />
            </KpiGrid>

            {!boxesAreDeclared(boxVocab) ? (
              <Body dim>
                {boxVocab?.message
                  || 'No device departments are declared for this company, so boxes cannot be counted here.'}
              </Body>
            ) : boxDeclarationFitsNothing(boxVocab, total.boxes, storeRowsSeen) ? (
              <Body dim>
                This company declares device {boxVocab?.field || 'department'} values, but none of them
                matched a sale this month. Check the mapping on the web app before trusting the zero.
              </Body>
            ) : null}

            <SectionTitle>Still to go · company</SectionTitle>
            {!tgt ? (
              <Body dim>
                {tq.isLoading ? 'Loading targets…'
                  : tq.data?.degraded ? 'Targets could not be read for this month.'
                    : 'No targets are saved for this month.'}
              </Body>
            ) : (
              <>
                <StatRow label="Activations to go"
                  value={toGo('store', 'TOTAL', 'activations') === null
                    ? '—' : count(toGo('store', 'TOTAL', 'activations'))}
                  tone="warn" strong />
                <StatRow label="Accessories to go"
                  value={toGo('store', 'TOTAL', 'accessories') === null
                    ? '—' : money(toGo('store', 'TOTAL', 'accessories'))}
                  tone="warn" strong />
                <Body dim>A target is a whole month's figure, so these do not shrink with the date range.</Body>
              </>
            )}

            <SectionTitle>Top stores · activations</SectionTitle>
            {stores.length === 0 ? <Body dim>No store activity for this filter.</Body> :
              stores.map((r, i) => (
                <BarRow key={i} label={rowLabel(r)} value={Number(r.total_activation) || 0}
                  valueText={count(r.total_activation)} max={maxStore} tone="info"
                  right={rightOf('store', r)} />
              ))}

            <SectionTitle>Top reps · activations</SectionTitle>
            {reps.length === 0 ? <Body dim>No rep activity for this filter.</Body> :
              reps.map((r, i) => (
                <BarRow key={i} label={rowLabel(r)} value={Number(r.total_activation) || 0}
                  valueText={count(r.total_activation)} max={maxRep} tone="good"
                  right={rightOf('employee', r)} />
              ))}
          </>
        )}
      </ScrollView>
    </Screen>
  )
}

const styles = StyleSheet.create({
  c: { padding: spacing.lg, gap: spacing.lg, paddingBottom: spacing.xxl },
})
