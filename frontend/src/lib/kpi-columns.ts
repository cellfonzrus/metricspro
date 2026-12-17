// WHICH KPIs A REP SCREEN SHOWS — THE TENANT'S OWN DECLARATION, DEREFERENCED (index §COMMCALC-135).
//
// THE REPORTED DEFECT, owner 2026-12-17: *"the kpi metrics dont show the total store trade in from
// the imported report ... the category is also missing and so is the data"*. Measured in production
// the same day: the December advocate report carries 76 trade-ins over 36 advocates on the house org,
// migrations 1157/1159 are applied, and the pay engine already scores `tradein` from the feed. The
// only thing that could not show it was this surface — the KPI Metrics "By Rep" table built its
// columns from a seven-entry array typed into `commcalc/kpi/page.tsx`, each row naming its own label,
// its `kpi_values` key and its target config column. So a KPI could be declared, fed, scored and
// paid, and still be invisible, for every tenant.
//
// It is the SAME DEFECT the store half of that page had fixed in November (§COMMCALC-60: a `storeKey`
// map was the fourth home of "which column is which metric") and the same class as §COMMCALC-49.10,
// where a report answered one tenant's question out of another tenant's vocabulary. The store half
// was fixed; the rep half kept its copy. "Find the siblings before you ship" — this is the sibling.
//
// THE ONE HOME is the backend's `GET /commcalc/carrier-kpi-metrics`, whose `scored` list is the pay
// engine's OWN resolution (`router._kpi_defs_split` → `kpi_failing.defs_split`) for the period being
// looked at, so the columns on the screen and the metrics in the paid score cannot name different
// sets. This module turns that answer into columns and formats a value in the unit the backend
// declared. It is PURE and takes the response as an argument: no fetching, no defaults of its own,
// and nothing here knows the name of a single KPI.
//
// EVERY TENANT (project rule 2026-10-30). There is no house list to fall back to — a tenant that has
// declared nothing is handed the built-in set BY THE BACKEND, which is the only place that knows what
// this platform measures. A surface with its own list is exactly the "default that is really one
// tenant's vocabulary" the rule bans.

/** One entry of `GET /carrier-kpi-metrics`.scored / .pending — the backend's own declaration. */
export type KpiDefinition = {
  metric_key: string
  label?: string | null
  /** The `payout_config` column carrying this period's target, when the metric has one. */
  payout_config_col?: string | null
  target_default?: number | null
  /** COUNT, RATE, or null meaning "no declared unit" — `dlar_metric_catalog.metric_kind`. */
  kind?: 'count' | 'rate' | null
  /** 'rep', 'store' (rolled down to every rep there) or null when nothing feeds it. */
  grain?: 'rep' | 'store' | null
  /** False when no feed fills this metric, so a surface can say so rather than print dashes. */
  auto_fed?: boolean
  /** The first month this metric is scored in, when the tenant dated it. */
  effective_from?: string | null
}

export type KpiDefinitionSets = {
  scored?: KpiDefinition[] | null
  pending?: KpiDefinition[] | null
} | null | undefined

export type KpiColumn = {
  key: string
  label: string
  /** The target this period, or null when neither the config nor the declaration names one. */
  target: number | null
  kind: 'count' | 'rate' | null
  /** True when this month is actually scored on the metric; false for one declared for later. */
  scored: boolean
  autoFed: boolean
  effectiveFrom: string | null
}

function num(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

/**
 * The KPI columns to show for one period, scored ones first, then those declared for a later month.
 *
 * WHY A PENDING COLUMN IS SHOWN AT ALL. The owner ruled on 2026-12-11 that trade-ins are scored
 * "effective January", and the carrier was already delivering December's figures. Dropping the
 * column is what hid the figure; scoring it in December would move December's pay. Showing it,
 * marked not-yet-scored, is the only answer that does neither.
 *
 * THE TARGET IS THIS PERIOD'S, falling back to the declaration's default — and a ZERO is a target.
 * The array this replaces read `Number(cfg[col]) || def`, which treats a deliberate 0 as unset.
 */
export function repKpiColumns(defs: KpiDefinitionSets, cfg: Record<string, unknown> | null | undefined): KpiColumn[] {
  const conf = cfg || {}
  const out: KpiColumn[] = []
  const seen = new Set<string>()
  const take = (list: KpiDefinition[] | null | undefined, scored: boolean) => {
    for (const d of list || []) {
      const key = String(d?.metric_key || '').trim()
      if (!key || seen.has(key)) continue
      seen.add(key)
      const fromCfg = d.payout_config_col ? num(conf[d.payout_config_col]) : null
      out.push({
        key,
        label: String(d.label || key),
        target: fromCfg !== null ? fromCfg : num(d.target_default),
        kind: d.kind === 'count' || d.kind === 'rate' ? d.kind : null,
        scored,
        autoFed: d.auto_fed !== false,
        effectiveFrom: d.effective_from ? String(d.effective_from) : null,
      })
    }
  }
  take(defs?.scored, true)
  take(defs?.pending, false)
  return out
}

/**
 * A measured value in the unit the backend declared, or null when nothing was measured.
 *
 * NULL IS NOT ZERO, and this platform has paid for the difference (§19.26): an absent measurement
 * rendered as 0 reads as "this person sold none" and scores as a failure against the target. The
 * caller renders a dash.
 *
 * THE UNIT IS DECLARED, NOT ASSUMED. The array this replaces printed `value.toFixed(1) + '%'` for
 * every KPI, which is right for the house seven (all rates) and wrong for a count — trade-ins, and
 * also the `acts` / `quota` / `tablets` counts LuxeLink and Vzone have already declared and have been
 * reading as percentages. A metric with no declared kind gets no suffix: saying nothing is the only
 * honest thing to say about a unit nobody has told us.
 */
export function formatKpiValue(v: unknown, kind: 'count' | 'rate' | null): string | null {
  const n = num(v)
  if (n === null) return null
  if (kind === 'rate') return n.toFixed(1) + '%'
  return Number.isInteger(n) ? String(n) : String(Math.round(n * 100) / 100)
}

/** "target 55%" / "target 3" / null when there is no target to state. */
export function kpiTargetLabel(target: number | null, kind: 'count' | 'rate' | null): string | null {
  if (target === null || target === undefined) return null
  return 'target ' + target + (kind === 'rate' ? '%' : '')
}
