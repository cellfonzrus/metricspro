// WHICH KPIs A REP SCREEN SHOWS — THE TENANT'S OWN DECLARATION, DEREFERENCED (index §COMMCALC-136).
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


// ── WHAT STILL HAS TO HAPPEN BEFORE THIS KPI CARRIES A FIGURE ───────────────────────────────────
//
// OWNER DIRECTIVE 2026-12-17: *"if the system pull the trade in report then it shoudl ask teh user
// to map the new kpi added to data being pulled for the kpi so it is easy and we dont land in to the
// manual issue, if the manual option is there it is great but it does not let it enter any value,
// also for email it should give a link to set up the email import path - all new addtions should
// have a work flow assigned to"*.
//
// THE DEFECT. Declaring a KPI was a dead end: the screen took a key, a label and a target and said
// nothing about where the number would come from. The owner declared Trade-Ins and got a category
// that could never fill — and nothing on any screen said so, because a metric nothing feeds reads
// `no_data`, which is excluded from the met-count rather than failing. The next step was known to
// the system all along (`auto_fed`, `source_mode`, the catalog of mappable columns); it was simply
// never put in front of the person.
//
// This is PURE and says ONE thing: what this KPI needs next, in the person's words, with the place
// to do it. The screen renders it; it does not work it out.

export type KpiSetupState =
  | 'fed'               // a column of the pulled report fills it — nothing to do
  | 'mapping_unknown'   // mapped to a column this report does not carry
  | 'needs_source'      // nothing fills it and nothing has been chosen
  | 'manual'            // somebody types it in — and there is a place to do that
  | 'email'             // it arrives by email import — which has to be set up

export type KpiSetupStep = {
  state: KpiSetupState
  /** One sentence a person can act on. Never names a database column to a tenant. */
  text: string
  /** Where to go to finish it, or null when there is nothing to finish. */
  href: string | null
  linkText: string | null
  /** True when this KPI will show “—” for everybody until somebody acts. */
  blocking: boolean
}

/** Where a hand-entered KPI is typed, and where an email feed is wired. One spelling of each. */
export const KPI_MANUAL_ENTRY_HREF = '/commcalc/kpi'
export const KPI_EMAIL_IMPORT_HREF = '/commcalc/email-imports'

export function kpiSetupStep(
  metric: { metric_key?: string; label?: string | null; auto_fed?: boolean; feed_column?: string | null; source_mode?: string | null },
  mappable: { key: string; label: string }[] | null | undefined,
): KpiSetupStep {
  const name = String(metric?.label || metric?.metric_key || 'This KPI')
  const mapped = String(metric?.feed_column || '').trim()
  const known = (mappable || []).find(m => m.key === mapped)
  if (mapped && !known) {
    // MISSING BEATS WRONG: the server refuses an unknown column on save, so this can only be a
    // mapping made before the report changed shape. Say which one, never silently ignore it.
    return {
      state: 'mapping_unknown', blocking: true,
      text: `${name} is mapped to a figure the imported report no longer carries, so it shows “—” for everybody. Pick another figure.`,
      href: null, linkText: null,
    }
  }
  if (mapped) {
    return { state: 'fed', blocking: false, href: null, linkText: null,
             text: `Fills automatically from “${known?.label}” on the imported report.` }
  }
  if (metric?.auto_fed) {
    return { state: 'fed', blocking: false, href: null, linkText: null,
             text: 'Fills automatically from the imported report.' }
  }
  const mode = String(metric?.source_mode || '').trim().toLowerCase()
  if (mode === 'email') {
    return {
      state: 'email', blocking: true,
      text: `${name} is set to arrive by email. Its import path has to be set up before any figure lands.`,
      href: KPI_EMAIL_IMPORT_HREF, linkText: 'Set up the email import',
    }
  }
  if (mode === 'manual') {
    return {
      state: 'manual', blocking: false,
      text: `${name} is hand-entered. Type a value per store under Manual KPI entry.`,
      href: KPI_MANUAL_ENTRY_HREF, linkText: 'Enter values',
    }
  }
  return {
    state: 'needs_source', blocking: true,
    text: `Nothing fills ${name} yet, so it shows “—” for everybody. Map it to a figure on the imported report, or set it to hand entry or email.`,
    href: null, linkText: null,
  }
}
