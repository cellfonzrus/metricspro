'use client'
import { useState, useEffect } from 'react'
import { api, ORG_ID } from '@/lib/client'
import { usePeriod } from '@/lib/period-context'
import { ExportButtons, ExportPayload, ExportColumn } from '@/lib/export'
import { formatKpiValue, kpiTargetLabel, repKpiColumns, type KpiDefinition } from '@/lib/kpi-columns'
import { SendReportButton } from '@/lib/send-report'
import { useReportKinds } from '@/lib/report-kinds'
import type { ReportKindRow } from '@/lib/carrier-scope'

// THE REP-GRAIN KPI ARRAY USED TO BE HERE, and it was the copy that decided what a person could
// see. Seven entries, each naming a label, its `kpi_values` key and its target config column
// (`{ k: 'atu', label: 'ATU %', repKey: 'atu', tcfg: 'kpi_atu_target', def: 55 }`). It is deleted,
// for the same reason the `storeKey` map beside it was deleted in November (§COMMCALC-60).
//
// THE REPORTED DEFECT, owner 2026-12-17: KPI Metrics did not show trade-ins and could not have. The
// December advocate report carries the figures, migrations 1157/1159 are applied, and the pay engine
// already scores `tradein` — but a KPI absent from that array was invisible however it was declared,
// fed, scored or paid. The columns now come from `GET /carrier-kpi-metrics`, whose `scored` list is
// the pay engine's OWN resolution for this period, so declaring a KPI once puts it on the screen, in
// the export and in the Send bar, for every tenant. `backend/harness_dlar_metric_catalog.py` §D
// fails the build if either hand-typed map comes back.
//
// SEVEN WAS NEVER THE NUMBER EITHER (owner 2026-09-24: "what are the seven kpis, it shows only 6").
// The count is whatever the tenant has declared — eight on the house org from 2026-12-17, seventeen
// on one tenant, twenty-nine on another. A literal count in a surface is the same defect as a literal
// list of keys.

// One entry of `GET /dlar-store-catalog`.metrics — the backend's own declaration, not a shape this
// page invents. `scored` is the KPI metric_key when the column carries a scored KPI (so the target
// and the pass/fail colouring apply), null otherwise. `available` is false when the column's
// migration has not been applied yet, and `reason` says so — a figure nobody has given us is
// reported as unavailable, never as 0, which would read as "the store sold none". The sentence rides
// the §19.36 key `reason` because it may name a setup internal: the API boundary gives a tenant the
// one neutral house sentence there and the platform super admin the detail, so this page renders
// whatever it is handed and never composes that wording itself.
type StoreMetric = {
  key: string; label: string; group: string; kind: 'count' | 'rate'
  scored: string | null; available: boolean; reason: string | null
}

// One row of `GET /dlar-store/{period}`: store identity plus whatever figures the catalog says this
// database carries. Flat by construction — a figure is a number the carrier published, a string the
// endpoint echoed, or null/absent meaning NOBODY PUBLISHED ONE. Never 0 for the last of those.
type StoreRow = Record<string, string | number | null | undefined>

// The groups a person picks between, labelled. Order and membership come from the catalog; only the
// words are here, and 'all' is this page's own option rather than one of the backend's groups.
const GROUP_LABELS: Record<string, string> = {
  all: 'All figures', scored: 'Scored KPIs', activations: 'Activations', trade_ins: 'Trade-ins',
  attach: 'Attach & quality', loyalty: 'Loyalty', target: 'Target & projection', trend: 'Trend',
}

// WHICH TENANTS THE MTD EMAIL IMPORT IS FOR IS NOT THIS PAGE'S DECISION (owner 2026-12-17, index
// §COMMCALC-135). It is the registry row's own `applies_to_carrier`, read through the ONE visibility
// function (`useReportKinds().feedFor`) exactly as every upload surface reads it — and the import
// route asks the SAME question server-side, so the panel below can never be drawn on a tenant whose
// paste the server would refuse. The key is a registry key, the scope is data on the row; no carrier,
// master agent or tenant is named here or in the panel's copy, which is the row's own label.
//
// THE DEFECT: the panel was rendered unconditionally, so a tenant on another carrier was invited to
// import a report that is not theirs — "it shoudl not say import paramount email in cellfonz ru s".
const MTD_EMAIL_KIND = 'ma_kpi_mtd_email'

const cellBase = { textAlign: 'right' as const, padding: '8px 10px', borderBottom: '1px solid var(--border)' }

export default function KPIPage() {
  const { period } = usePeriod()
  const [repData, setRepData] = useState<any[]>([])
  const [storeData, setStoreData] = useState<any[]>([])
  const [cfg, setCfg] = useState<any>({})
  const [loading, setLoading] = useState(true)
  const [view, setView] = useState<'rep' | 'store'>('rep')
  // Step 1 of the applies?/loaded? two-step: is the MTD email report a kind THIS tenant is offered?
  const mtdEmail = useReportKinds().feedFor(MTD_EMAIL_KIND)
  const [storeFilter, setStoreFilter] = useState('')
  const [repFilter, setRepFilter] = useState('')
  // STANDARD FILTERS (project report rule 2026-10-30) + the metric picker the owner asked for on
  // 2026-11-10 ("filtered by the kpi and out regular filters"). The date/look-back filter is the
  // period selector in the page chrome (`usePeriod`), shared by every report — not a second one here.
  const [marketFilter, setMarketFilter] = useState('')
  const [metricGroup, setMetricGroup] = useState('all')
  const [kpiFilter, setKpiFilter] = useState('')              // a scored metric_key, or ''
  const [kpiFilterMode, setKpiFilterMode] = useState<'missed' | 'met'>('missed')
  const [catalog, setCatalog] = useState<{ metrics: StoreMetric[]; groups: string[]; markets: string[]; has_rows: boolean; note: string | null }>(
    { metrics: [], groups: [], markets: [], has_rows: true, note: null })
  // THE CARRIER'S OWN EMPLOYEE-LEVEL FIGURES (owner 2026-12-10, index §COMMCALC-118). The advocate
  // report has been sending per-person figures — three trade-in columns among them — that no surface
  // read, because `dlar_sweep.REP_FIELDS` had no reader outside the sweep. Same shape as the store
  // view beside it and from the same one home, so a column the feed starts landing appears here
  // without a frontend change.
  const [repFeed, setRepFeed] = useState<{ rows: StoreRow[]; out_of_scope: number | null; scope_note: string | null }>(
    { rows: [], out_of_scope: null, scope_note: null })
  const [repCatalog, setRepCatalog] = useState<{ metrics: StoreMetric[]; groups: string[]; has_rows: boolean; note: string | null }>(
    { metrics: [], groups: [], has_rows: true, note: null })
  // WHICH KPIs THIS TENANT IS SCORED ON THIS MONTH, and which it has declared for a later one
  // (§COMMCALC-136). The backend's own resolution, never a list in this file — see the note at the
  // top of this module for the defect that cost.
  const [kpiDefs, setKpiDefs] = useState<{ scored: KpiDefinition[]; pending: KpiDefinition[] }>(
    { scored: [], pending: [] })

  useEffect(() => {
    setLoading(true)
    Promise.all([
      api(`/api/v1/commcalc/commissions/${encodeURIComponent(period)}?org_id=${ORG_ID}`).catch(() => []),
      api(`/api/v1/commcalc/config/${encodeURIComponent(period)}?org_id=${ORG_ID}`).catch(() => ({})),
      api(`/api/v1/commcalc/dlar-store/${encodeURIComponent(period)}?org_id=${ORG_ID}`).catch(() => []),
      // WHICH FIGURES EXIST — the backend's own declaration (index §COMMCALC-60). Fetched rather
      // than hardcoded so a column the feed starts landing appears here without a frontend change.
      api(`/api/v1/commcalc/dlar-store-catalog?org_id=${ORG_ID}`).catch(() => null),
      api(`/api/v1/commcalc/dlar-rep/${encodeURIComponent(period)}?org_id=${ORG_ID}`).catch(() => null),
      api(`/api/v1/commcalc/dlar-rep-catalog?org_id=${ORG_ID}`).catch(() => null),
      // PERIOD-SCOPED on purpose: a metric the tenant dated to a later month must not be scored in
      // this one, and must still be listed, which is what `pending` is for.
      api(`/api/v1/commcalc/carrier-kpi-metrics?org_id=${ORG_ID}&period=${encodeURIComponent(period)}`).catch(() => null),
    ]).then(([comms, config, stores, cat, repRaw, repCat, kdefs]) => {
      setRepData(comms || [])
      setCfg(config || {})
      setStoreData(stores || [])
      if (cat) setCatalog(cat)
      if (repRaw) setRepFeed(repRaw)
      if (repCat) setRepCatalog(repCat)
      if (kdefs) setKpiDefs({ scored: kdefs.scored || [], pending: kdefs.pending || [] })
    }).catch(console.error).finally(() => setLoading(false))
  }, [period])

  // The rep table's columns: the declared set, with this period's target on each. One derivation,
  // shared by the table, the export and the Send bar, so what a person sees is what they send.
  const kpiColumns = repKpiColumns(kpiDefs, cfg)
  // A declared metric nothing fills reads as a column of dashes unless the surface says otherwise.
  // MEASURED 2026-12-17: the house org's new `trade_in` row matched no feed column, so every rep
  // resolved no_data — and no_data is excluded from the met-count, so nothing complained.
  const unfedColumns = kpiColumns.filter(c => !c.autoFed)
  // {metric_key → this period's target}, from the SAME derivation the columns come from, because the
  // store view scores its own figures against the same declared targets and a second map would be a
  // second answer. A metric with no target at all is simply absent, which every reader already
  // handles — it used to fall back to a house default that was one tenant's number.
  const targets: Record<string, number> = Object.fromEntries(
    kpiColumns.filter(c => c.target !== null).map(c => [c.key, c.target as number]))

  // ── THE STORE VIEW'S COLUMNS, from the catalog ────────────────────────────────────────────────
  // A figure whose column the database has not been given yet is kept OUT of the grid and named
  // under it with its reason, rather than rendered as an empty column a person has to interpret.
  const storeMetrics = catalog.metrics.filter(m => m.available)
  const unavailable = catalog.metrics.filter(m => !m.available)
  const scoredMetrics = storeMetrics.filter(m => m.scored)
  const shownMetrics = metricGroup === 'all' ? storeMetrics
    : storeMetrics.filter(m => m.group === metricGroup)
  const groupOptions = ['all', ...catalog.groups.filter(g => storeMetrics.some(m => m.group === g))]

  // ── THE EMPLOYEE VIEW'S CARRIER COLUMNS, from the same catalog at the rep grain ───────────────
  const repFeedMetrics = repCatalog.metrics.filter(m => m.available)
  const repUnavailable = repCatalog.metrics.filter(m => !m.available)
  const repFeedRows = repFeed.rows
    .filter(r => !repFilter || String(r.rep_name || r.advocate_name || '') === repFilter)

  function storeVal(s: StoreRow, key: string): number | undefined {
    const raw = s?.[key]
    const n = Number(raw)
    return raw == null || raw === '' || isNaN(n) ? undefined : n
  }

  // "KPIs met" at store grain counts over the SCORED figures that were actually measurable here —
  // never a fixed denominator, because three of the seven are not published at this grain.
  function storeMet(s: StoreRow) {
    return scoredMetrics.filter(m => {
      const v = storeVal(s, m.key)
      return v != null && v >= (targets[m.scored as string] ?? Infinity)
    }).length
  }

  // ONE CELL, THE DECLARED UNIT, AND NO COLOUR IT CANNOT JUSTIFY (§COMMCALC-136).
  //  · the value is formatted in the unit the backend declared — '70.6%' for a rate, '3' for a count.
  //    Printing every KPI as a percentage is what made the eighth metric unshowable and what renders
  //    other tenants' declared counts wrong today.
  //  · pass/fail colouring needs a target AND a month that scores this metric. A metric declared for
  //    a later month is REPORTED: its figure is shown plainly, because colouring it against a target
  //    nobody is being held to yet says this person failed something that is not being measured.
  //  · absent stays absent. A 0 here would say the person sold none (§19.26).
  function KPICell({ val, col }: { val: unknown; col: { target: number | null; kind: 'count' | 'rate' | null; scored: boolean } }) {
    const text = formatKpiValue(val, col.kind)
    if (text === null) {
      return <td style={{ ...cellBase, color: 'var(--text3)' }}>—</td>
    }
    const n = Number(val)
    const judged = col.scored && col.target !== null
    const met = judged && n >= (col.target as number)
    const colour = !judged ? 'var(--text2)'
      : met ? 'var(--green)' : n >= (col.target as number) * 0.8 ? 'var(--amber)' : 'var(--red)'
    const targetText = col.scored ? kpiTargetLabel(col.target, col.kind) : 'not scored yet'
    return (
      <td style={cellBase}>
        <span style={{ fontWeight: 600, fontSize: 13, color: colour }}>{text}</span>
        {targetText && <div style={{ fontSize: 10, color: 'var(--text3)' }}>{targetText}</div>}
      </td>
    )
  }

  // Rep rows: only reps that have KPI data, then apply the store + rep filters.
  const repRows = repData
    .filter(r => r.kpi_values && Object.keys(r.kpi_values).length > 0)
    .filter(r => !storeFilter || r.store === storeFilter)
    .filter(r => !repFilter || (r.storeops_name || r.epay_salesperson) === repFilter)

  // Store rows: the standard filters, then the KPI filter. address is the unique store key
  // (location is a coarse dealer name shared across stores), so filter + label on address.
  //
  // THE KPI FILTER (owner 2026-11-10, "filtered by the kpi"). A store with NO value for the chosen
  // KPI is excluded from both directions rather than counted as missing it: nobody published a
  // figure for it, and calling that a miss would accuse a store of something nobody measured.
  const storeRows = storeData
    .filter(s => !storeFilter || s.address === storeFilter)
    .filter(s => !marketFilter || (s.market || '') === marketFilter)
    .filter(s => {
      if (!kpiFilter) return true
      const m = scoredMetrics.find(x => x.scored === kpiFilter)
      if (!m) return true
      const v = storeVal(s, m.key)
      if (v == null) return false
      const t = targets[kpiFilter] ?? 0
      return kpiFilterMode === 'met' ? v >= t : v < t
    })

  // Filter dropdown options (store list depends on the active view). Markets come from the
  // catalog — the canonical union list the backend resolver can actually bind, so a market option
  // here can never be one no store resolves to.
  const storeOptions = (view === 'rep'
    ? Array.from(new Set(repData.map(r => r.store).filter(Boolean)))
    : Array.from(new Set(storeData.map(s => s.address).filter(Boolean)))
  ).sort()
  const repOptions = Array.from(new Set(repData.map(r => r.storeops_name || r.epay_salesperson).filter(Boolean))).sort()
  const marketOptions = (catalog.markets.length
    ? catalog.markets
    : Array.from(new Set(storeData.map(s => s.market).filter(Boolean)))).slice().sort()

  function switchView(v: 'rep' | 'store') {
    setView(v); setStoreFilter(''); setRepFilter('')
    setMarketFilter(''); setKpiFilter(''); setMetricGroup('all')
  }

  const count = view === 'rep' ? repRows.length : storeRows.length

  // Export reflects the active view + filters (called at click time).
  function buildPayload(): ExportPayload {
    let cols: ExportColumn[]
    let rows: any[]
    let sheetName: string
    if (view === 'rep') {
      cols = [
        { header: 'Rep', get: r => r.storeops_name || r.epay_salesperson },
        { header: 'Store', get: r => r.store },
        { header: 'Tier %', align: 'right', get: r => Math.round((r.tier || 0) * 100) },
        // THE EXPORT IS THE VIEW, from the same one derivation, so a figure a person can see is a
        // figure they can send — and a KPI the tenant declares reaches the file with no change here.
        ...kpiColumns.map((c): ExportColumn => ({
          header: c.scored ? c.label : `${c.label} (from ${c.effectiveFrom || 'later'})`,
          align: 'right' as const,
          get: r => formatKpiValue((r.kpi_values || {})[c.key], c.kind) ?? '',
        })),
        { header: 'KPIs Met', align: 'right', get: r => `${r.kpis_met}/${r.total_kpis}` },
      ]
      rows = repRows
      sheetName = 'KPI by Rep'
    } else {
      // The EXPORT IS THE VIEW (and so is what the Send bar sends): the same catalog-derived
      // columns, the same filters. A figure a person can see is a figure they can send.
      cols = [
        { header: 'Store', get: s => s.address || s.location },
        { header: 'Dealer', get: s => s.location },
        { header: 'Market', get: s => s.market || '' },
        ...shownMetrics.map(m => ({
          header: m.label, align: 'right' as const,
          get: (s: StoreRow) => { const v = storeVal(s, m.key); return v == null ? '' : Math.round(v * 100) / 100 },
        })),
        { header: 'KPIs Met', align: 'right', get: s => `${storeMet(s)}/${scoredMetrics.length}` },
      ]
      rows = storeRows
      sheetName = 'KPI by Store'
    }
    const filterParts = [
      storeFilter || null,
      view === 'rep' ? (repFilter || null) : (marketFilter || null),
      view === 'store' && kpiFilter
        ? `${scoredMetrics.find(m => m.scored === kpiFilter)?.label ?? kpiFilter} ${kpiFilterMode}`
        : null,
      view === 'store' && metricGroup !== 'all' ? GROUP_LABELS[metricGroup] ?? metricGroup : null,
    ].filter(Boolean)
    const filterLabel = filterParts.length ? filterParts.join(' · ') : (view === 'rep' ? 'All reps' : 'All stores')
    return {
      title: `KPI Metrics — ${view === 'rep' ? 'By Rep' : 'By Store'}`,
      subtitle: `${period} · ${filterLabel} · From DLAR Elevate Go`,
      filename: `kpi-metrics-${view}-${String(period).replace(/[^a-z0-9]+/gi, '-').toLowerCase()}`,
      sheets: [{ name: sheetName, rows, columns: cols }],
    }
  }

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 16, flexWrap: 'wrap', gap: 12 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>KPI Metrics</h1>
          <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0' }}>
            {period} · From DLAR Elevate Go report · {count} {view === 'rep' ? 'reps' : 'stores'} with KPI data
          </p>
          <a href="/commcalc/productivity" style={{ fontSize: 12.5, color: 'var(--accent)', display: 'inline-block', marginTop: 4 }}>
            🏅 Productivity &amp; Reviews (per-employee output/hour · stack ranking · performance review) →
          </a>
        </div>
        {!loading && count > 0 && <><ExportButtons payload={buildPayload} /><SendReportButton exportPayload={buildPayload} compact /></>}
      </div>

      {/* Filter bar: view toggle + store filter + rep filter */}
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 16, flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', background: 'var(--surface2)', padding: 3, borderRadius: 8, gap: 3 }}>
          {(['rep', 'store'] as const).map(v => (
            <button key={v} onClick={() => switchView(v)} className="btn" style={{
              background: view === v ? 'var(--c-bg-ffffff)' : 'transparent',
              color: view === v ? 'var(--accent)' : 'var(--text2)',
              fontSize: 13, boxShadow: view === v ? '0 1px 3px rgba(0,0,0,0.1)' : 'none',
            }}>
              {v === 'store' ? '🏪 By Store' : '👤 By Rep'}
            </button>
          ))}
        </div>

        <select className="select" value={storeFilter} onChange={e => setStoreFilter(e.target.value)}>
          <option value="">All stores</option>
          {storeOptions.map(s => <option key={s} value={s}>{String(s).substring(0, 45)}</option>)}
        </select>

        {view === 'rep' && (
          <select className="select" value={repFilter} onChange={e => setRepFilter(e.target.value)}>
            <option value="">All reps</option>
            {repOptions.map(r => <option key={r} value={r}>{r}</option>)}
          </select>
        )}

        {/* STANDARD FILTERS + THE KPI FILTER (owner 2026-11-10). The market list is the canonical
            union the backend resolver binds, so no option here can match nothing. */}
        {view === 'store' && marketOptions.length > 0 && (
          <select className="select" value={marketFilter} onChange={e => setMarketFilter(e.target.value)}>
            <option value="">All markets</option>
            {marketOptions.map(m => <option key={m} value={m}>{m}</option>)}
          </select>
        )}

        {view === 'store' && groupOptions.length > 1 && (
          <select className="select" value={metricGroup} onChange={e => setMetricGroup(e.target.value)}
            title="Which figures to show">
            {groupOptions.map(g => <option key={g} value={g}>{GROUP_LABELS[g] ?? g}</option>)}
          </select>
        )}

        {view === 'store' && scoredMetrics.length > 0 && (
          <>
            <select className="select" value={kpiFilter} onChange={e => setKpiFilter(e.target.value)}
              title="Show only stores by how they did on one KPI">
              <option value="">Any KPI</option>
              {scoredMetrics.map(m => <option key={m.key} value={m.scored as string}>{m.label}</option>)}
            </select>
            {kpiFilter && (
              <select className="select" value={kpiFilterMode}
                onChange={e => setKpiFilterMode(e.target.value as 'met' | 'missed')}>
                <option value="missed">below target</option>
                <option value="met">at or above target</option>
              </select>
            )}
          </>
        )}

        {(storeFilter || repFilter || marketFilter || kpiFilter || metricGroup !== 'all') && (
          <button className="btn btn-secondary" style={{ fontSize: 12, padding: '4px 10px' }}
            onClick={() => { setStoreFilter(''); setRepFilter(''); setMarketFilter(''); setKpiFilter(''); setMetricGroup('all') }}>✕ Clear</button>
        )}
      </div>

      {loading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}><div className="spinner" /></div>
      ) : count === 0 ? (
        <div className="card" style={{ textAlign: 'center', padding: 60, color: 'var(--text3)' }}>
          {/* NOTHING MEASURED MEANS NOTHING IDENTIFIED, AND THE SURFACE SAYS SO (§COMMCALC-49.10).
              When the catalog reports this organisation has no store rows at all, that sentence is
              the backend's — one tenant must never be told "0" because another tenant's carrier is
              the only one publishing. */}
          {view === 'store'
            ? (catalog.note
               || (storeData.length
                   ? 'No store matches these filters for this period.'
                   : 'No store KPI data — the store KPI feed is empty for this period.'))
            : 'No rep KPI data — import the DLAR report and run the calculation.'}
        </div>
      ) : view === 'rep' ? (
        <>
        <div className="table-wrapper">
          <table>
            <thead>
              <tr>
                <th>Rep</th><th>Store</th><th>Tier</th>
                {kpiColumns.map(c => (
                  <th key={c.key} style={{ textAlign: 'right' }}>
                    {c.label}
                    {/* A column this month is not scored on says so in its own header, so nobody
                        reads a reported figure as a missed target. */}
                    {!c.scored && c.effectiveFrom && (
                      <div style={{ fontSize: 10, fontWeight: 400, color: 'var(--text3)' }}>from {c.effectiveFrom}</div>
                    )}
                  </th>
                ))}
                <th style={{ textAlign: 'right' }}>KPIs Met</th>
              </tr>
            </thead>
            <tbody>
              {repRows.map((r, i) => {
                const kv = r.kpi_values || {}
                const tierPct = Math.round((r.tier || 0) * 100)
                return (
                  <tr key={i}>
                    <td style={{ fontWeight: 500 }}>{r.storeops_name || r.epay_salesperson}</td>
                    <td style={{ color: 'var(--text3)', fontSize: 12 }}>{String(r.store || '').substring(0, 25)}</td>
                    <td>
                      <span className={`badge ${tierPct >= 100 ? 'badge-green' : tierPct >= 75 ? 'badge-amber' : 'badge-red'}`}>{tierPct}%</span>
                    </td>
                    {kpiColumns.map(c => <KPICell key={c.key} val={kv[c.key]} col={c} />)}
                    <td style={{ ...cellBase, fontWeight: 700 }}>
                      {/* The tier thresholds are the TENANT'S (`payout_config` t100 / t75), not 7
                          and 5 — those were this file's third copy of a declared fact, and an eighth
                          scored metric makes them wrong for the house org too. The row's own tier is
                          what was actually paid, so the colour follows it. */}
                      <span style={{ color: (r.tier || 0) >= 1 ? 'var(--green)' : (r.tier || 0) >= 0.75 ? 'var(--amber)' : 'var(--red)' }}>
                        {r.kpis_met}/{r.total_kpis}
                      </span>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
          {/* A DECLARED METRIC NOTHING FILLS SAYS SO (§COMMCALC-136). MEASURED on the house org
              2026-12-17: a Trade-Ins category was declared with a key no feed map carries, so every
              rep resolved no_data — and no_data is left out of the met-count rather than failing, so
              the category looked like a working KPI while nothing could ever fill it. A column of
              dashes is not an answer; naming the metric and what it needs is. */}
          {unfedColumns.length > 0 && (
            <p style={{ fontSize: 12, color: 'var(--amber)', margin: '10px 0 0' }}>
              {unfedColumns.length === 1 ? 'This KPI has' : 'These KPIs have'} no data source yet:{' '}
              <b>{unfedColumns.map(c => c.label).join(', ')}</b>. Nothing fills{' '}
              {unfedColumns.length === 1 ? 'it' : 'them'}, so every rep reads “—”. Map{' '}
              {unfedColumns.length === 1 ? 'it' : 'them'} to a column of the imported report, or turn
              on hand entry, on <b>KPI Definitions</b>.
            </p>
          )}
          {/* ── THE CARRIER'S OWN FIGURES, PER PERSON (owner 2026-12-10, §COMMCALC-118) ──────────
              A SEPARATE TABLE, DELIBERATELY, AND THIS IS THE WHOLE REASON. The table above is the
              commission snapshot; this one is the carrier's advocate report as it landed. Joining
              them would mean matching a person across two spellings, and the roster spells the
              market manager `Ismail` while his sales arrive as `Ismail Khan` — a name match that
              looks right puts one person's figures under another's name, which is worse than two
              tables. The link is the declared alias chain (Rep names), and until a person is in it
              their rows stay side by side rather than silently merged. */}
          {repFeedMetrics.length > 0 && repFeedRows.length > 0 && (
            <div style={{ marginTop: 22 }}>
              <h3 style={{ fontSize: 14, margin: '0 0 6px' }}>Carrier figures by advocate</h3>
              <p style={{ fontSize: 12, color: 'var(--text3)', margin: '0 0 8px' }}>
                Straight from the carrier&apos;s advocate report for {period}, as it landed. Reported
                only — none of these figures moves pay.
              </p>
              <div className="table-wrapper">
                <table>
                  <thead>
                    <tr>
                      <th>Advocate</th>
                      {repFeedMetrics.map(m => (
                        <th key={m.key} style={{ textAlign: 'right' }}>{m.label}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {repFeedRows.map((r, i) => (
                      <tr key={i}>
                        <td style={{ fontWeight: 500 }}>{String(r.rep_name || r.advocate_name || '—')}</td>
                        {/* An absent figure stays absent. A 0 here would say this person sold none,
                            which is the plausible-looking zero this whole change came out of. */}
                        {repFeedMetrics.map(m => {
                          const v = storeVal(r, m.key)
                          return (
                            <td key={m.key} style={{ ...cellBase, fontSize: 13 }}>
                              {v == null ? <span style={{ color: 'var(--text3)' }}>—</span>
                                : m.kind === 'rate' ? v.toFixed(1) + '%'
                                : Number.isInteger(v) ? String(v) : v.toFixed(2)}
                            </td>
                          )
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {/* Both sentences are the BACKEND's. One says who could not be placed at a store and
                  is therefore not shown; the other names a figure whose column does not exist yet,
                  with its reason, because leaving it out would read as "the carrier does not send
                  this" and showing it empty would read as zero. */}
              {repFeed.scope_note && (
                <p style={{ fontSize: 12, color: 'var(--text3)', margin: '8px 0 0' }}>{repFeed.scope_note}</p>
              )}
              {repUnavailable.length > 0 && (
                <p style={{ fontSize: 12, color: 'var(--text3)', margin: '8px 0 0' }}>
                  {repUnavailable.length} further per-person figure{repUnavailable.length === 1 ? '' : 's'} the
                  carrier sends {repUnavailable.length === 1 ? 'is' : 'are'} not stored yet
                  ({repUnavailable.map(m => m.label).join(', ')}){repUnavailable[0].reason ? ` — ${repUnavailable[0].reason}` : '.'}
                </p>
              )}
            </div>
          )}
          {repFeedMetrics.length > 0 && repFeedRows.length === 0 && repCatalog.note && (
            <p style={{ fontSize: 12, color: 'var(--text3)', marginTop: 18 }}>{repCatalog.note}</p>
          )}
        </>
      ) : (
        <>
        <div className="table-wrapper">
          <table>
            <thead>
              <tr>
                <th>Store</th>
                <th style={{ textAlign: 'left' }}>Market</th>
                {shownMetrics.map(m => (
                  <th key={m.key} style={{ textAlign: 'right' }}>{m.label}</th>
                ))}
                <th style={{ textAlign: 'right' }}>KPIs Met</th>
              </tr>
            </thead>
            <tbody>
              {storeRows.map((s, i) => {
                const met = storeMet(s)
                return (
                  <tr key={i}>
                    <td style={{ fontWeight: 500 }}>
                      {s.address || s.location}
                      {s.location && <div style={{ fontSize: 11, color: 'var(--text3)', fontWeight: 400 }}>{s.location}</div>}
                    </td>
                    <td style={{ fontSize: 12, color: 'var(--text3)' }}>{s.market || '—'}</td>
                    {/* A SCORED figure gets its target and its colour; an unscored one is just the
                        number the carrier published, and `—` where it published none. A zero here
                        would say the store sold none, which is the defect this whole change came
                        from — so an absent figure stays absent. */}
                    {shownMetrics.map(m => {
                      const v = storeVal(s, m.key)
                      if (m.scored) {
                        return <KPICell key={m.key} val={v}
                          col={{ target: targets[m.scored] ?? null, kind: m.kind, scored: true }} />
                      }
                      return (
                        <td key={m.key} style={{ ...cellBase, fontSize: 13 }}>
                          {v == null ? <span style={{ color: 'var(--text3)' }}>—</span>
                            : m.kind === 'rate' ? v.toFixed(1) + '%'
                            : Number.isInteger(v) ? String(v) : v.toFixed(2)}
                        </td>
                      )
                    })}
                    <td style={{ ...cellBase, fontWeight: 700 }}>
                      <span style={{ color: met >= scoredMetrics.length ? 'var(--green)' : met >= scoredMetrics.length - 2 ? 'var(--amber)' : 'var(--red)' }}>{met}/{scoredMetrics.length}</span>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        {/* A FIGURE WHOSE COLUMN DOES NOT EXIST YET IS NAMED, WITH ITS REASON. Leaving it out would
            read as "the carrier does not publish this"; showing it empty would read as zero. */}
        {unavailable.length > 0 && (
          <p style={{ fontSize: 12, color: 'var(--text3)', margin: '8px 0 0' }}>
            {unavailable.length} further figure{unavailable.length === 1 ? '' : 's'} the carrier
            sends {unavailable.length === 1 ? 'is' : 'are'} not stored yet
            ({unavailable.map(m => m.label).join(', ')}){unavailable[0].reason ? ` — ${unavailable[0].reason}` : '.'}
          </p>
        )}
        </>
      )}

      {/* OFFERED, OR NOT DRAWN. 'checking' renders nothing (honest before it loads);
          'unknown' — the registry could not be read — says so rather than offering a door
          whose tenant nobody has confirmed. */}
      {mtdEmail.applies === 'defined' && mtdEmail.kind && (
        <MtdEmailImport period={period} kind={mtdEmail.kind} />
      )}
      {mtdEmail.applies === 'unknown' && (
        <p style={{ fontSize: 12, color: 'var(--text3)', marginTop: 16 }}>
          Could not check which reports this company is offered, so the email import is not shown.
        </p>
      )}
      <ManualKpiSection period={period} stores={storeData} />
    </div>
  )
}

// THE PASTE DOOR FOR ONE REGISTRY ROW. Its words are the ROW'S words (`label` / `what_in_it`),
// so a tenant reads the name the registry gives this report and the page spells no vendor.
function MtdEmailImport({ period, kind }: { period: string; kind: ReportKindRow }) {
  const [html, setHtml] = useState('')
  const [preview, setPreview] = useState<any[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')

  async function run(dry: boolean) {
    if (!html.trim()) { setMsg('Paste the report HTML first.'); return }
    setBusy(true); setMsg('')
    try {
      const r: any = await api(`/api/v1/commcalc/kpi-import/paramount?org_id=${ORG_ID}`, {
        method: 'POST', body: JSON.stringify({ period, html, dry_run: dry }),
      })
      setPreview(r.preview || [])
      setMsg(dry ? `Parsed ${r.stores} store(s), ${r.values} value(s). Review, then Import.` : `✓ Imported ${r.saved} value(s) for ${r.stores} store(s).`)
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) } finally { setBusy(false) }
  }

  return (
    <div className="card" style={{ marginTop: 24, padding: 16 }}>
      <h2 style={{ fontSize: 16, fontWeight: 700, margin: '0 0 4px' }}>Import {kind.label}</h2>
      <p style={{ fontSize: 12.5, color: 'var(--text2)', margin: '0 0 10px' }}>
        {kind.what_in_it ? kind.what_in_it + ' ' : ''}Paste the email body below; its figures are stored
        per door as <b>email</b> values for <b>{period}</b>. Component counts stay on the rep-pay basis.
      </p>
      <textarea value={html} onChange={e => setHtml(e.target.value)} placeholder="<table>…Door TSP…</table>"
        style={{ width: '100%', minHeight: 90, fontFamily: 'monospace', fontSize: 12 }} />
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginTop: 10 }}>
        <button className="btn" disabled={busy} onClick={() => run(true)}>{busy ? '…' : 'Preview'}</button>
        <button className="btn btn-primary" disabled={busy || !preview} onClick={() => run(false)}>Import</button>
        {msg && <span style={{ fontSize: 12 }}>{msg}</span>}
      </div>
      {preview && preview.length > 0 && (
        <div style={{ overflowX: 'auto', marginTop: 10 }}>
          <table style={{ fontSize: 12, borderCollapse: 'collapse' }}>
            <thead><tr>{['Door', 'Zulu%', '3MR%', 'TWP%'].map(h => <th key={h} style={{ textAlign: 'left', padding: '3px 12px 3px 0' }}>{h}</th>)}</tr></thead>
            <tbody>{preview.map((p: any) => (
              <tr key={p.store_code}>
                <td style={{ padding: '2px 12px 2px 0' }}>{p.store_code}</td>
                <td style={{ padding: '2px 12px 2px 0' }}>{p.zulu ?? '—'}</td>
                <td style={{ padding: '2px 12px 2px 0' }}>{p.tmr3 ?? '—'}</td>
                <td style={{ padding: '2px 12px 2px 0' }}>{p.twp ?? '—'}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}

// WHICH metrics get a hand-entry box is the TENANT'S registry answer, not a list in this file.
//
// Owner (2026-09-25), looking at a Boost estate: "Manual KPI entry — Zulu · TWP · Address Checks …
// these dont belong on boost tenant, remove from cellfnz rus". The three were a literal array here,
// so EVERY tenant was asked to hand-enter another tenant's metrics — and the mode toggle POSTed a
// definition, so touching it would have CREATED a TWP row for an org that has no TWP.
//
// The registry already knew better. This grid now shows the metrics THIS org has defined that no
// feed fills (`auto_fed: false`, derived server-side from the feed maps' one home). Boost's seven
// are all auto-fed → the grid has nothing to offer and hides itself. LuxeLink's door-report metrics
// have no feed → they appear, for LuxeLink only. Nothing here names a metric, a carrier or a tenant.
type ManualMetric = { key: string; label: string }

function ManualKpiSection({ period, stores }: { period: string; stores: any[] }) {
  const [metrics, setMetrics] = useState<ManualMetric[]>([])
  // THE TENANT'S OWN STORES, not the ones the carrier happened to publish (owner 2026-12-17:
  // *"if the manual option is there it is great but it does not let it enter any value"*).
  //
  // MEASURED, production, 2026-12-17: `commcalc.raw_dlar_store` has rows for ONE org — 246 for the
  // house org and NONE for any other tenant. This grid listed its stores from that feed, so a tenant
  // whose carrier publishes no store report had a hand-entry table with every column and NO ROWS:
  // LuxeLink, with 20 stores and 17 hand-entered KPIs declared, and Vzone with 29, could not type a
  // single value. The one feature that exists precisely for metrics no feed fills was reachable only
  // where a feed already existed.
  //
  // So the roster decides, and the carrier's own addresses are UNIONED on top rather than replaced —
  // a store that could be typed into yesterday must not lose its box because the roster spells it
  // differently. `/commcalc/stores` is the existing per-org store list (no new endpoint).
  const [roster, setRoster] = useState<Record<string, unknown>[]>([])
  useEffect(() => {
    api(`/api/v1/commcalc/stores?org_id=${ORG_ID}`)
      .then((r: unknown) => {
        const rows = Array.isArray(r) ? r : (r as { rows?: unknown } | null)?.rows
        setRoster(Array.isArray(rows) ? (rows as Record<string, unknown>[]) : [])
      })
      .catch(() => setRoster([]))
  }, [])
  const [modes, setModes] = useState<Record<string, string>>({})
  const [rows, setRows] = useState<any[]>([])
  const [edits, setEdits] = useState<Record<string, string>>({})   // `${entity}|${metric}` -> value
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')

  useEffect(() => {
    api(`/api/v1/commcalc/carrier-kpi-metrics?org_id=${ORG_ID}`)
      .then((r: any) => setMetrics(
        (r?.metrics || [])
          .filter((m: any) => m && m.is_active !== false && m.auto_fed === false)
          .sort((a: any, b: any) => (a.sort ?? 0) - (b.sort ?? 0))
          .map((m: any) => ({ key: String(m.metric_key), label: String(m.label || m.metric_key) }))))
      .catch(() => setMetrics([]))
  }, [])

  function load() {
    api(`/api/v1/commcalc/kpi-actuals?period=${encodeURIComponent(period)}&scope=store&org_id=${ORG_ID}`)
      .then((act: any) => {
        setModes(act.source_modes || {})
        setRows(act.rows || [])
        const e: Record<string, string> = {}
        for (const r of (act.rows || [])) if (r.source === 'manual') e[`${r.entity}|${r.metric_key}`] = r.value ?? ''
        setEdits(e)
      }).catch(() => { setModes({}); setRows([]); setEdits({}) })
  }
  useEffect(load, [period])

  // The entity a typed value is filed under is the store ADDRESS, because that is the string the pay
  // row carries and the engine looks the value up by (`calculator._rep_actuals`). KNOWN LIMIT,
  // measured 2026-12-17 and NOT fixed here: that lookup is an exact string match, and on the house
  // org only 19 of 26 pay-row store strings equal a roster address, so some stores' hand-entered
  // values do not reach their reps. That is a store-IDENTITY defect (the `store_identity_index` one
  // home resolves exactly this and is not wired into the KPI actuals path) and it predates this
  // grid — it is reported, never papered over here.
  const storeList = (() => {
    const out: { code: string; label: string }[] = []
    const seen = new Set<string>()
    const add = (code: unknown, label: unknown) => {
      const c = String(code || '').trim()
      if (!c || seen.has(c)) return
      seen.add(c)
      out.push({ code: c, label: String(label || c) })
    }
    for (const s of roster) add(s.store_address, s.store_address || s.store_code)
    for (const s of stores) add(s.address || s.store_code, s.address || s.location || s.store_code)
    return out
  })()

  async function setMode(metric: string, mode: string) {
    setModes(m => ({ ...m, [metric]: mode }))
    try {
      await api(`/api/v1/commcalc/carrier-kpi-metrics?org_id=${ORG_ID}`, {
        method: 'POST',
        // label comes from the registry row we are ALREADY showing — this edits a definition the
        // org has, and can never bring a new metric into existence for a tenant that lacks it.
        body: JSON.stringify({ metric_key: metric, label: metrics.find(x => x.key === metric)?.label || metric, source_mode: mode }),
      })
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) }
  }

  async function save() {
    setBusy(true); setMsg('')
    const entries: any[] = []
    for (const [k, v] of Object.entries(edits)) {
      const [entity, metric_key] = k.split('|')
      if ((modes[metric_key] || 'manual') !== 'manual') continue   // only persist manual-mode metrics
      entries.push({ entity, metric_key, value: v })
    }
    try {
      const r: any = await api(`/api/v1/commcalc/kpi-actuals?org_id=${ORG_ID}`, {
        method: 'POST', body: JSON.stringify({ period, scope: 'store', entries }),
      })
      setMsg(`✓ Saved ${r.saved} value(s).`); load()
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) } finally { setBusy(false) }
  }

  // Every KPI this org has defined arrives on its own → there is nothing to hand-enter, so the whole
  // section stays out of the page rather than rendering an empty table asking for nothing.
  if (metrics.length === 0) return null

  return (
    <div className="card" style={{ marginTop: 24, padding: 16 }}>
      <h2 style={{ fontSize: 16, fontWeight: 700, margin: '0 0 4px' }}>
        Manual KPI entry — {metrics.map(m => m.label).join(' · ')}
      </h2>
      <p style={{ fontSize: 12.5, color: 'var(--text2)', margin: '0 0 12px' }}>
        These KPIs are defined for this tenant but no feed fills them yet. Enter values per store in <b>Manual</b> mode; flip a
        metric to <b>Email</b> once its import is wired — both sources are kept, so switching never loses data. The
        Management-Incentive Pull reads these for the qualification gate. Add or remove metrics on <b>KPI Definitions</b>.
      </p>
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', fontSize: 13, borderCollapse: 'collapse' }}>
          <thead>
            <tr>
              <th style={{ textAlign: 'left', padding: '6px 8px' }}>Store</th>
              {metrics.map(m => (
                <th key={m.key} style={{ textAlign: 'right', padding: '6px 8px' }}>
                  <div>{m.label}</div>
                  <div style={{ display: 'inline-flex', gap: 2, marginTop: 2 }}>
                    {['manual', 'email'].map(md => (
                      <button key={md} className="btn" onClick={() => setMode(m.key, md)} style={{
                        fontSize: 10, padding: '1px 6px',
                        background: (modes[m.key] || 'manual') === md ? 'var(--accent)' : 'var(--surface2)',
                        color: (modes[m.key] || 'manual') === md ? 'var(--c-fg-ffffff)' : 'var(--text2)',
                      }}>{md}</button>
                    ))}
                  </div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {storeList.length === 0 && <tr><td colSpan={1 + metrics.length} style={{ padding: 12, color: 'var(--text3)' }}>This company has no stores on its roster yet, so there is nothing to enter a value against. Add stores under Store Setup.</td></tr>}
            {storeList.map(s => (
              <tr key={s.code} style={{ borderTop: '1px solid var(--border)' }}>
                <td style={{ padding: '4px 8px' }}>{s.label.substring(0, 40)}</td>
                {metrics.map(m => {
                  const manual = (modes[m.key] || 'manual') === 'manual'
                  const key = `${s.code}|${m.key}`
                  if (manual) return (
                    <td key={m.key} style={{ padding: '4px 8px', textAlign: 'right' }}>
                      <input type="number" style={{ width: 70, textAlign: 'right' }} value={edits[key] ?? ''} onChange={e => setEdits(ed => ({ ...ed, [key]: e.target.value }))} />
                    </td>
                  )
                  const emailRow = rows.find(r => r.entity === s.code && r.metric_key === m.key && r.source === 'email')
                  return <td key={m.key} style={{ padding: '4px 8px', textAlign: 'right', color: 'var(--text3)' }}>{emailRow?.value ?? '—'} <span style={{ fontSize: 9 }} title="from email import">✉</span></td>
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginTop: 12 }}>
        <button className="btn btn-primary" disabled={busy} onClick={save}>{busy ? '…' : 'Save manual values'}</button>
        {msg && <span style={{ fontSize: 12 }}>{msg}</span>}
      </div>
    </div>
  )
}
