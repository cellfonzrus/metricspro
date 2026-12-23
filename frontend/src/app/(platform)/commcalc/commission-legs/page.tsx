'use client'
import { useEffect, useState, useCallback, useMemo, Fragment } from 'react'
import { api, fmt, ORG_ID } from '@/lib/client'
import { usePeriod } from '@/lib/period-context'
import StandardFilterBar from '@/components/StandardFilterBar'
import ReportExportBar, { type ExportColumn } from '@/components/ReportExportBar'
import { TrendChart } from '@/components/TrendChart'
import { emptyStandardFilter, type StandardFilterValue } from '@/lib/standard-filters'
import { useActiveCarrier } from '@/lib/auth-context'
import { SetupNotice, setupFailed } from '@/lib/setupNotice'
import DrillDownPanel, {
  DrillToggle, DrillTileLinks, useDrillTile,
  type DrillExtraColumn, type DrillPanel, type DrillRow,
} from '@/components/DrillDownPanel'

// COMMISSION LEGS — what we made, by month-of-life (owner directives 2026-08-04 + 2026-08-05)
//
//   2026-08-04: "1st Month commission which is paid the same month of the activation and the other is
//    M2-M12 commission, any commission received for an activated number after the activated month will
//    be in this category."
//   2026-08-05: "we need to see what we made in M1 and other months and how much is on ATU and how
//    much is on residual."
//
// TWO TABS, one job each:
//   💰 What we made  — the BREAKOUT: every stream of carrier money (commission, comprehensive comp,
//                      MI, ATU, VidaPay airtime margin) split into M1, M2, M3 … individually, plus
//                      Unsplit, with a month-over-month trend. Read-only.
//   🧩 Map a label   — the admin surface that RESOLVES what the carrier files leave ambiguous. Most
//                      carrier labels name their own month ("New Activation Bounty - Month 3") and are
//                      attributed automatically; the ones that don't sit in Unsplit until a human
//                      decides, because guessing would silently move money between two columns the
//                      owner reads. Behaviour here is unchanged from what shipped.
//
// Reporting only. Nothing on this page changes what anybody is PAID — it changes which report column a
// dollar the company already received is displayed in.

type Row = {
  label: string; amount: number; lines: number; sources: string[]; categories: string[]
  bucket: string; leg_month: number | null; why: string; overridden: boolean; override_note: string
}
type Cell = { legs: Record<string, number>; m1: number; m2_12: number; unsplit: number; total: number; lines: number }
type Stream = {
  key: string; label: string; group: string; in_total: boolean; source: string; splits_on: string
  periods: Record<string, Cell>
  legs: Record<string, number>; m1: number; m2_12: number; unsplit: number; total: number
  meta?: { unsplit_fields?: string[]; airtime_on_residual_orders?: number }
}
type GroupTotal = {
  group: string; label: string; by_period: Record<string, number>
  legs: Record<string, number>; m1: number; m2_12: number; unsplit: number; total: number
}
// THE STORE AXIS (owner ask 2026-12-20) — one row per store, the months side by side, pivoted by the
// SAME server module that pivots the leg trend. `months_present` decides the rung columns, so M7
// appears the day the feed carries it and nothing here counts to 6 or 12.
type StoreMonth = {
  period: string; m1: number; m2_12: number; unsplit: number; total: number
  partial?: boolean; ladder: Record<string, number>
}
type StoreRow = {
  store_key: string; store: string; store_code: string; market: string; unattributed: boolean
  months: Record<string, StoreMonth>; ladder: Record<string, number>
  total: number; complete_total: number
  first: string | null; last: string | null
  delta: number | null; delta_pct: number | null
  worst_rung: { key: string; label: string; delta: number; from: number; to: number } | null
}
type StoreAxis = {
  group: string; label: string; rows: StoreRow[]; totals: StoreRow
  ties: Record<string, { shown: number; company: number; ok: boolean; gap: number }>
  all_ties: boolean
  ladder_months: string[]; ladder_labels: Record<string, string>
}
/** What the store-axis request answers. Typed rather than `any`, because every field below is read
 *  on screen and a silently missing one would render as a blank figure. */
type StoreAxisPayload = {
  periods?: string[]
  stores?: Record<string, StoreAxis>
  store_streams?: Record<string, Record<string, unknown>>
  store_picks?: { picked: string[]; picked_keys: string[]; keys: string[]
                  bound: string[]; unbound: string[]; basis: string[] }
  partial_months?: string[]
  unattributed_label?: string
  store_basis?: string
  notes?: string[]
}
/** One exported per-store row — the grid's own cells, keyed by the column's `field`. */
type StoreSheetRow = Record<string, string | number | null>
// ── THE COHORT VIEW (owner ask 2026-12-22, §COMMCALC-140) — every trailing payment tied back to the
// activation month that earned it, with the EXPECTED figure from this company's own declared
// schedule beside it. `expected` and `realisation` are deliberately `number | null`: null is "nobody
// declared a rate for this" and is a different answer from 0, which would read as "owed nothing".
type CohortCell = {
  received: number; expected: number | null; realisation: number | null; why: string | null
  activation_month?: string | null; payment_period?: string | null
  partial?: boolean; cohort_lines?: number | null
  // §COMMCALC-141 — how much of `expected` the carrier is OBLIGED to pay, how much it may withdraw
  // on notice, and how much rests on a rate that says neither. `null` wherever `expected` is null:
  // "$0.00 owed" would be a statement about a contract nobody has made.
  contractual?: number | null; withdrawable?: number | null; unstated?: number | null
  kinds?: string[]
}
type CohortRow = {
  store_key: string; store: string; store_code: string; market: string; unattributed: boolean
  activation_month?: string | null; activation_month_label?: string
  payment_period?: string | null
  rungs: Record<string, CohortCell>
  received: number; received_compared: number; expected: number | null; realisation: number | null
  contractual?: number | null; withdrawable?: number | null; unstated?: number | null
}
type CohortPayload = {
  periods?: string[]; rungs?: string[]; rung_labels?: Record<string, string>
  cohort_rows?: CohortRow[]; payment_rows?: CohortRow[]
  totals?: { received: number; expected: number | null; received_compared: number
             received_without_expected: number; cells: number; cells_compared: number
             cells_without_expected: number; realisation: number | null
             contractual_total: number | null; withdrawable_total: number | null
             unstated_total: number | null; withdrawable_share: number | null }
  withdrawable_note?: string | null; withdrawable_notice_days?: number | null
  unstated_kind_note?: string | null
  limits?: { limit: string; note: string; cells: number; received: number; months: string[] }[]
  ties?: { shown: number; report: number; ok: boolean; gap: number }
  declaration?: { declared: boolean; incomplete: number; note: string | null
                  ladders: { component: string | null; rate_type: string | null; value: number | null
                             first_rung: number | null; last_rung: number | null
                             rung?: number | null; commission_kind?: string | null
                             commission_kind_label?: string | null; withdrawable?: boolean
                             spf_notice_days?: number | null }[] }
  first_activation_month?: string | null
  unattributed_label?: string; basis?: string; line_match_note?: string
  why_text?: Record<string, string>; notes?: string[]
}

const LEG_LABEL: Record<string, string> = { m1: '1st Month', trailing: 'M2–M12', unsplit: 'Unsplit' }
const LEG_TINT: Record<string, string> = { m1: '#065f46', trailing: '#1d4ed8', unsplit: '#9a3412' }
const WHY_TEXT: Record<string, string> = {
  label_override: 'you set this label explicitly',
  month_in_label: 'the label names its own month',
  no_month_in_label: 'the label never states a month — nothing was guessed',
  activation_date: "the subscriber's activation date",
  no_activation_date: 'no usable activation date on the line',
  activation_split_disabled: 'residual splitting is switched off for this org',
}
const GROUP_TINT: Record<string, string> = {
  commission: '#065f46', comp: '#6d28d9', residual: '#1d4ed8', reference: '#9a3412',
}
const inp: React.CSSProperties = { padding: '6px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, background: 'var(--surface)' }
const th: React.CSSProperties = { padding: '5px 8px', fontSize: 11, color: 'var(--text3)', textTransform: 'uppercase', textAlign: 'right', whiteSpace: 'nowrap' }
const thL: React.CSSProperties = { ...th, textAlign: 'left' }
const td: React.CSSProperties = { padding: '5px 8px', fontSize: 12.5, textAlign: 'right', whiteSpace: 'nowrap' }
const tdL: React.CSSProperties = { ...td, textAlign: 'left' }
const shortP = (p: string) => (p || '').replace(/^(\w{3})\w*\s(\d{4})$/, '$1 $2')
const legHead = (k: string) => (k === 'unsplit' ? 'Unsplit' : `M${k}`)

// §CORE-17.3k — the extra columns a breakout panel carries off each cell's own `fields`: how many
// lines the feed delivered that month, and how that month's money split. A month with no lines at all
// is the one shown without a figure, because an absent file is not a month that paid nothing.
const cellNum = (r: DrillRow, field: string) => {
  const v = r.fields?.[field]
  return typeof v === 'number' ? v : null
}
const cellCash = (r: DrillRow, field: string) => {
  const v = cellNum(r, field)
  return v === null ? '—' : fmt(v)
}
const CELL_DRILL_COLUMNS: DrillExtraColumn[] = [
  {
    header: 'Lines',
    get: r => (r.fields?.detail == null ? '—' : String(r.fields.detail)),
    sortValue: r => (r.fields?.detail == null ? '' : String(r.fields.detail)),
  },
  { header: '1st month', get: r => cellCash(r, 'm1'), sortValue: r => cellNum(r, 'm1') },
  { header: 'M2–M12', get: r => cellCash(r, 'm2_12'), sortValue: r => cellNum(r, 'm2_12') },
  { header: 'Unsplit', get: r => cellCash(r, 'unsplit'), sortValue: r => cellNum(r, 'unsplit') },
]

export default function CommissionLegsPage() {
  const { period } = usePeriod()
  // Active-carrier lens: the "a VidaPay/Total tenant has none" empty-state caveat is a Total-side note,
  // so show it only under the Total lens for a dual-carrier tenant. Single-carrier tenants unchanged.
  const { activeCarrier } = useActiveCarrier()
  const [tab, setTab] = useState<'made' | 'cohort' | 'map'>('made')

  // ── tab 1: the breakout ──────────────────────────────────────────────────────────────────────
  const [bo, setBo] = useState<any>(null)
  const [boLoading, setBoLoading] = useState(true)
  const [win, setWin] = useState(6)
  const [pivot, setPivot] = useState<'legs' | 'months'>('legs')
  const [filt, setFilt] = useState<StandardFilterValue>(emptyStandardFilter())
  // The STORE AXIS is loaded BESIDE the headline rather than inside it. Master-agent money has no
  // account-grained aggregate in the database, so a store grain means paging the daily-transaction
  // rows (measured 2026-12-20: 2.3s -> 23.7s on a 12-month window for the largest tenant). Asking for
  // it as its own request keeps the figures on screen immediately and fills the grid in behind them.
  const [sx, setSx] = useState<StoreAxisPayload | null>(null)
  const [sxLoading, setSxLoading] = useState(true)
  const [sxGroup, setSxGroup] = useState('commission')
  // ── tab 3: the cohort view. Its own request, because it reads the activation statement BESIDE the
  // payment feed and a reader of tab 1 should not pay for a question they did not ask.
  const [co, setCo] = useState<CohortPayload | null>(null)
  const [coLoading, setCoLoading] = useState(false)
  const [cohortView, setCohortView] = useState<'payment' | 'cohort'>('payment')

  // ── tab 2: the label map (unchanged) ─────────────────────────────────────────────────────────
  const [rows, setRows] = useState<Row[]>([])
  const [cfg, setCfg] = useState<any>(null)
  const [resolved, setResolved] = useState<any>(null)
  const [ready, setReady] = useState(true)
  const [mapReady, setMapReady] = useState(true)
  const [unsplitTotal, setUnsplitTotal] = useState(0)
  const [months, setMonths] = useState(6)
  const [onlyUnsplit, setOnlyUnsplit] = useState(false)
  const [q, setQ] = useState('')
  const [msg, setMsg] = useState('')
  const [loading, setLoading] = useState(true)

  const marketsKey = filt.markets.join(',')
  const storesKey = filt.stores.join(',')
  // THE STORE THE READER TICKED IS ONE STORE, HOWEVER THIS REPORT'S FEED SPELLS IT (§CORE-87).
  // `storeKeys` is the pick resolved into every spelling the roster knows, computed by
  // `StandardFilterBar` through `lib/store-market.storePickKeys`; this page used to send only the
  // pick itself. The SERVER resolves both through the one home for store identity, so the figures do
  // not depend on which half answered — sending it is belt and braces, not the mechanism.
  const storeKeysKey = (filt.storeKeys || []).join(',')

  const breakoutQuery = useCallback((byStore: boolean) => {
    const qs = new URLSearchParams({ period, months: String(win), org_id: ORG_ID,
                                     by_store: byStore ? '1' : '0' })
    if (marketsKey) qs.set('market', marketsKey)
    if (storesKey) qs.set('store', storesKey)
    if (storeKeysKey) qs.set('store_keys', storeKeysKey)
    return qs.toString()
  }, [period, win, marketsKey, storesKey, storeKeysKey])

  const loadBreakout = useCallback(async () => {
    setBoLoading(true)
    try {
      setBo(await api(`/api/v1/commcalc/commission-received-breakout?${breakoutQuery(false)}`))
    } catch (e: any) { setBo(null); setMsg(e?.message || 'Load failed') }
    finally { setBoLoading(false) }
  }, [breakoutQuery])

  const loadStoreAxis = useCallback(async () => {
    setSxLoading(true)
    try {
      setSx(await api(`/api/v1/commcalc/commission-received-breakout?${breakoutQuery(true)}`))
    } catch (e: unknown) { setSx(null); setMsg(e instanceof Error ? e.message : 'Load failed') }
    finally { setSxLoading(false) }
  }, [breakoutQuery])

  const loadCohort = useCallback(async () => {
    setCoLoading(true)
    try {
      setCo(await api(`/api/v1/commcalc/commission-received-cohort?${breakoutQuery(true)}`))
    } catch (e: unknown) { setCo(null); setMsg(e instanceof Error ? e.message : 'Load failed') }
    finally { setCoLoading(false) }
  }, [breakoutQuery])

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const d = await api(`/api/v1/commcalc/commission-leg-labels?period=${encodeURIComponent(period)}&months=${months}&org_id=${ORG_ID}`)
      setRows(d?.labels || []); setResolved(d?.config || null)
      setReady(d?.rollup_ready !== false); setMapReady(d?.map_ready !== false)
      setUnsplitTotal(d?.unsplit_total || 0)
    } catch (e: any) { setMsg(e?.message || 'Load failed') }
    finally { setLoading(false) }
  }, [period, months])

  useEffect(() => { loadBreakout().then(loadStoreAxis) }, [loadBreakout, loadStoreAxis])
  // ONE effect for both lazy tabs, deliberately: each is loaded only when its tab is opened (the
  // cohort view reads the activation statement beside the payment feed and a reader of tab 1 should
  // not pay for a question they did not ask).
  useEffect(() => {
    if (tab === 'map') load()
    if (tab === 'cohort') loadCohort()
  }, [tab, load, loadCohort])
  useEffect(() => { api(`/api/v1/commcalc/commission-leg-config?org_id=${ORG_ID}`).then(setCfg).catch(() => setCfg(null)) }, [])

  function flash(m: string) { setMsg(m); setTimeout(() => setMsg(''), 4000) }

  async function setBucket(label: string, bucket: string) {
    try {
      await api(`/api/v1/commcalc/commission-leg-labels?org_id=${ORG_ID}`, {
        method: 'POST', body: JSON.stringify({ label, bucket }),
      })
      flash(bucket ? `“${label}” → ${LEG_LABEL[bucket]}` : `“${label}” back to automatic`)
      load()
    } catch (e: any) { flash(e?.message || setupFailed('Save failed')) }
  }

  const shown = rows.filter(r =>
    (!onlyUnsplit || r.bucket === 'unsplit') &&
    (!q.trim() || r.label.toLowerCase().includes(q.trim().toLowerCase())))
  const tot = (b: string) => rows.filter(r => r.bucket === b).reduce((s, r) => s + (r.amount || 0), 0)

  // ── breakout derivations ─────────────────────────────────────────────────────────────────────
  const streams: Stream[] = useMemo(() => bo?.streams || [], [bo])
  const periods: string[] = useMemo(() => bo?.periods || [], [bo])
  const groups: GroupTotal[] = useMemo(() => bo?.groups || [], [bo])
  const legCols: string[] = useMemo(() => {
    const ns = (bo?.leg_columns || []).map((n: number) => String(n))
    return streams.some(s => s.legs?.unsplit) ? [...ns, 'unsplit'] : ns
  }, [bo, streams])
  // §CORE-17.3k — the panels the server folded: one per group-tile figure, one per stream total.
  // NO client narrowing: the store and market filters here are query parameters, so the server's own
  // fold already covers exactly what is on screen (harness_batch11_drilldown §Y11 fails the build if
  // `drill-narrow` is wired in). One panel is open at a time, rendered below the tile strip.
  const panels: Record<string, DrillPanel> = useMemo(() => bo?.drilldown || {}, [bo])
  const drill = useDrillTile(panels)
  const refStreams = streams.filter(s => !s.in_total)
  const airtime = streams.find(s => s.key === 'ma_airtime')
  const namedUnsplit = streams.find(s => (s.meta?.unsplit_fields || []).length > 0)

  const trendData = periods.map(p => {
    const row: any = { name: shortP(p) }
    groups.forEach(g => { row[g.group] = g.by_period?.[p] || 0 })
    const comm = streams.filter(s => s.in_total && s.group === 'commission')
    row.m1 = comm.reduce((a, s) => a + (s.periods[p]?.m1 || 0), 0)
    row.m2_12 = comm.reduce((a, s) => a + (s.periods[p]?.m2_12 || 0), 0)
    return row
  })

  // RULE FOUR — what you see is what exports. Both pivots ship, each as its own sheet.
  const legSheetCols: ExportColumn[] = [
    { header: 'Money', field: 'label', get: (r: any) => r.label },
    { header: 'Group', field: 'group', get: (r: any) => r.group },
    ...legCols.map(k => ({ header: legHead(k), field: `leg_${k}`, money: true, get: (r: any) => r[`leg_${k}`] || 0 })),
    { header: '1st Month', field: 'm1', money: true, get: (r: any) => r.m1 },
    { header: 'M2–M12', field: 'm2_12', money: true, get: (r: any) => r.m2_12 },
    { header: 'Total', field: 'total', money: true, get: (r: any) => r.total },
  ]
  const legSheetRows = streams.map(s => ({
    label: s.in_total ? s.label : `${s.label} (cross-check — in no total)`,
    group: bo?.group_labels?.[s.group] || s.group,
    ...Object.fromEntries(legCols.map(k => [`leg_${k}`, s.legs?.[k] || 0])),
    m1: s.m1, m2_12: s.m2_12, total: s.total,
  }))
  const monthSheetCols: ExportColumn[] = [
    { header: 'Money', field: 'label', get: (r: any) => r.label },
    { header: 'Group', field: 'group', get: (r: any) => r.group },
    ...periods.map(p => ({ header: p, field: `p_${p}`, money: true, get: (r: any) => r[`p_${p}`] || 0 })),
    { header: 'Total', field: 'total', money: true, get: (r: any) => r.total },
  ]
  const monthSheetRows = streams.map(s => ({
    label: s.in_total ? s.label : `${s.label} (cross-check — in no total)`,
    group: bo?.group_labels?.[s.group] || s.group,
    ...Object.fromEntries(periods.map(p => [`p_${p}`, s.periods[p]?.total || 0])),
    total: s.total,
  }))

  // ── THE COHORT VIEW — derivations (owner ask 2026-12-22) ─────────────────────────────────────
  // Both row shapes come from the SERVER's one fold; the browser picks which one to show and never
  // re-pivots the money (a second pivot here would be free to disagree with the first).
  const cohortRows: CohortRow[] = useMemo(
    () => (cohortView === 'payment' ? co?.payment_rows : co?.cohort_rows) || [],
    [co, cohortView])
  const cohortRungs: string[] = useMemo(() => co?.rungs || [], [co])
  // RULE FOUR — what you see is what exports, including the rung columns the DATA produced and the
  // activation month each one belongs to. The export carries BOTH sides of every cell, because the
  // whole point of the view is the comparison.
  const cohortSheetCols: ExportColumn[] = useMemo(() => [
    { header: 'Store', field: 'store', get: (r: StoreSheetRow) => r.store },
    { header: 'Market', field: 'market', get: (r: StoreSheetRow) => r.market },
    { header: cohortView === 'payment' ? 'Money arrived' : 'Lines activated', field: 'major',
      get: (r: StoreSheetRow) => r.major },
    ...cohortRungs.flatMap(k => ([
      { header: `${co?.rung_labels?.[k] || k} received`, field: `r_${k}`, money: true,
        get: (r: StoreSheetRow) => r[`r_${k}`] },
      { header: `${co?.rung_labels?.[k] || k} expected`, field: `e_${k}`, money: true,
        get: (r: StoreSheetRow) => r[`e_${k}`] },
      // WHAT IS OWED AND WHAT MAY BE WITHDRAWN travels into the export too: a reader who takes the
      // expected column away in a spreadsheet must not lose the half of it that is discretionary.
      { header: `${co?.rung_labels?.[k] || k} owed`, field: `c_${k}`, money: true,
        get: (r: StoreSheetRow) => r[`c_${k}`] },
      { header: `${co?.rung_labels?.[k] || k} withdrawable`, field: `w_${k}`, money: true,
        get: (r: StoreSheetRow) => r[`w_${k}`] },
      { header: `${co?.rung_labels?.[k] || k} ${cohortView === 'payment' ? 'cohort' : 'paid in'}`,
        field: `o_${k}`, get: (r: StoreSheetRow) => r[`o_${k}`] },
    ])),
    { header: 'Received', field: 'received', money: true, get: (r: StoreSheetRow) => r.received },
    { header: 'Expected', field: 'expected', money: true, get: (r: StoreSheetRow) => r.expected },
    { header: 'Of that, owed', field: 'contractual', money: true,
      get: (r: StoreSheetRow) => r.contractual },
    { header: 'Of that, withdrawable on notice', field: 'withdrawable', money: true,
      get: (r: StoreSheetRow) => r.withdrawable },
    { header: 'Of that, promise unstated', field: 'unstated', money: true,
      get: (r: StoreSheetRow) => r.unstated },
    { header: 'Realisation %', field: 'realisation', get: (r: StoreSheetRow) => r.realisation },
  ], [cohortRungs, cohortView, co])
  const cohortSheetRows: StoreSheetRow[] = useMemo(() => cohortRows.map(r => ({
    store: r.unattributed ? (co?.unattributed_label || r.store) : r.store,
    market: r.market,
    major: cohortView === 'payment' ? (r.payment_period || '')
                                   : (r.activation_month_label || r.activation_month || ''),
    ...Object.fromEntries(cohortRungs.flatMap(k => {
      const c = r.rungs?.[k]
      return [[`r_${k}`, c ? c.received : null],
              [`e_${k}`, c ? c.expected : null],
              [`c_${k}`, c ? (c.contractual ?? null) : null],
              [`w_${k}`, c ? (c.withdrawable ?? null) : null],
              [`o_${k}`, c ? ((cohortView === 'payment' ? c.activation_month : c.payment_period)
                              || (c.why ? 'no month' : '')) : null]]
    })),
    received: r.received, expected: r.expected, realisation: r.realisation,
    contractual: r.contractual ?? null, withdrawable: r.withdrawable ?? null,
    unstated: r.unstated ?? null,
  })), [cohortRows, cohortRungs, cohortView, co])

  // ── THE STORE AXIS — how much each store RECEIVED, by month and by rung ──────────────────────
  const storeAxes: Record<string, StoreAxis> = useMemo(() => sx?.stores || {}, [sx])
  const axisGroups = useMemo(() => Object.keys(storeAxes), [storeAxes])
  const axis: StoreAxis | null = storeAxes[sxGroup] || storeAxes[axisGroups[0]] || null
  const axisMonths: string[] = useMemo(() => sx?.periods || periods, [sx, periods])
  const axisRungs: string[] = axis?.ladder_months || []
  const partials: string[] = useMemo(() => sx?.partial_months || [], [sx])
  const storeStreams = useMemo(() => sx?.store_streams || {}, [sx])
  // RULE FOUR — the per-store sheet carries exactly the columns the grid shows (WYSIWYG), including
  // the rung columns the DATA produced.
  const storeSheetCols: ExportColumn[] = [
    { header: 'Store', field: 'store', get: (r: StoreSheetRow) => r.store },
    { header: 'Code', field: 'code', get: (r: StoreSheetRow) => r.code },
    { header: 'Market', field: 'market', get: (r: StoreSheetRow) => r.market },
    ...axisMonths.map(p => ({ header: partials.includes(p) ? `${p} (part month)` : p,
                             field: `p_${p}`, money: true,
                             get: (r: StoreSheetRow) => r[`p_${p}`] || 0 })),
    ...axisRungs.map(k => ({ header: axis?.ladder_labels?.[k] || legHead(k), field: `r_${k}`,
                             money: true, get: (r: StoreSheetRow) => r[`r_${k}`] || 0 })),
    { header: 'Total', field: 'total', money: true, get: (r: StoreSheetRow) => r.total },
    { header: 'Change (first → last complete month)', field: 'delta', money: true,
      get: (r: StoreSheetRow) => r.delta },
    { header: 'Rung that fell hardest', field: 'worst', get: (r: StoreSheetRow) => r.worst },
  ]
  const storeSheetRow = (r: StoreRow) => ({
    store: r.unattributed ? (sx?.unattributed_label || r.store) : r.store,
    code: r.store_code, market: r.market,
    ...Object.fromEntries(axisMonths.map(p => [`p_${p}`, r.months?.[p]?.total || 0])),
    ...Object.fromEntries(axisRungs.map(k => [`r_${k}`, r.ladder?.[k] || 0])),
    total: r.total, delta: r.delta,
    worst: r.worst_rung ? `${r.worst_rung.label} ${fmt(r.worst_rung.delta)}` : '',
  })
  const storeSheetRows = axis ? [...axis.rows.map(storeSheetRow), storeSheetRow(axis.totals)] : []

  return (
    <div style={{ padding: 24, maxWidth: 1400 }}>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 12, flexWrap: 'wrap' }}>
        {/* Renamed per owner directive 2026-09-03 ("Commission legs to be renamed as Commission
            received over M1-M12"). The sidebar/hub label is DATA (mig 947 'nav_default' preset,
            tenant scope='nav' nickname overrides); this h1 carries the same default wording. */}
        <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>🧩 Commission received over M1-M12</h1>
        <span style={{ fontSize: 11, padding: '2px 8px', borderRadius: 999, background: 'rgba(34,197,94,.12)', color: 'var(--c-fg-16a34a)' }}>
          READ-ONLY · changes no pay
        </span>
      </div>
      <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 13, margin: '8px 0 12px', maxWidth: 980, lineHeight: 1.6 }}>
        Every dollar of carrier money the company receives belongs to a <b>month of life</b> of the number it was
        paid on. <b>M1</b> means it arrived in the same month the number activated; <b>M2, M3 …</b> mean it arrived
        that many months later, for a number that was already active. Money whose source never states a month sits
        in <b>Unsplit</b> — nothing is ever guessed.
      </p>

      <div style={{ display: 'flex', gap: 8, marginBottom: 14 }}>
        {([['made', '💰 What we made'], ['cohort', '📆 Which cohort paid'],
           ['map', '🧩 Map a label’s leg']] as const).map(([k, l]) => (
          <button key={k} className={tab === k ? 'btn' : 'btn btn-secondary'} style={{ fontSize: 13 }}
            onClick={() => setTab(k)}>{l}</button>
        ))}
      </div>

      {msg && <div style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 8, padding: '8px 12px', fontSize: 13, marginBottom: 12 }}>{msg}</div>}

      {/* ═══════════════ TAB 1 — WHAT WE MADE ═══════════════ */}
      {tab === 'made' && (
        <>
          <StandardFilterBar
            value={filt}
            onChange={setFilt}
            periodMode="none"
            show={{ period: false, stores: true, markets: true, reps: false }}
            optionsUrl={`/api/v1/core/filter-options?org_id=${ORG_ID}`}
            right={
              <>
                {/* The month itself comes from the app-wide period picker in the header — the same one
                    every commcalc report uses. This control sets how far BACK from it the trend reaches.
                    "Rep" is not offered: carrier money arrives per STORE or company-wide, never per rep. */}
                <label style={{ fontSize: 12, color: 'var(--text2)' }}>Window</label>
                <select style={inp} value={win} onChange={e => setWin(Number(e.target.value))}>
                  {[3, 6, 12, 24].map(m => <option key={m} value={m}>last {m} months to {period}</option>)}
                </select>
                <select style={inp} value={pivot} onChange={e => setPivot(e.target.value as 'legs' | 'months')}>
                  <option value="legs">Columns: M1, M2, M3 …</option>
                  <option value="months">Columns: month received</option>
                </select>
                <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={loadBreakout}>↻ Refresh</button>
                <ReportExportBar
                  title={`Commission received by leg — ${periods[0] || ''} to ${periods[periods.length - 1] || period}`}
                  subtitle={bo?.basis}
                  filters={filt}
                  filename={`commission_received_legs_${(period || '').replace(/\W+/g, '_').toLowerCase()}`}
                  sheets={[
                    { name: 'By month of life', columns: legSheetCols, rows: legSheetRows },
                    { name: 'By month received', columns: monthSheetCols, rows: monthSheetRows },
                    ...(axis ? [{ name: `Per store — ${axis.label}`, columns: storeSheetCols,
                                  rows: storeSheetRows }] : []),
                  ]}
                />
              </>
            }
          />

          {boLoading ? (
            <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}><div className="spinner" /></div>
          ) : !bo || !streams.length ? (
            <div style={{ border: '1px solid var(--border)', borderRadius: 10, padding: 16, fontSize: 13, color: 'var(--text2)', lineHeight: 1.7 }}>
              No carrier money in this window yet. Import a commission file for {period} — or, if this tenant is
              paid only through its Incentive Plans, this is correct and there is nothing to show here.
              {(bo?.gaps || []).length > 0 && (
                <ul style={{ marginTop: 8 }}>
                  {(bo.gaps || []).map((g: any) => (
                    <li key={g.stream}><b>{g.what}</b> — {g.why} Import it via {g.how}.</li>
                  ))}
                </ul>
              )}
            </div>
          ) : (
            <>
              {bo.identity_ok === false && (
                <div style={{ background: 'var(--c-bg-fef2f2)', border: '1px solid var(--c-bg-fca5a5)', color: 'var(--c-fg-991b1b)', borderRadius: 8, padding: '8px 12px', fontSize: 13, marginBottom: 12, fontWeight: 600 }}>
                  ⚠ A row&apos;s parts do not add back to its own total — treat this split as unreliable and report it.
                </div>
              )}
              {(bo.notes || []).map((n: string) => (
                <div key={n} style={{ background: 'var(--c-bg-fff7ed)', border: '1px solid var(--c-bg-fdba74)', color: 'var(--c-fg-9a3412)', borderRadius: 8, padding: '8px 12px', fontSize: 12.5, marginBottom: 10, lineHeight: 1.6 }}>⚠ {n}</div>
              ))}
              {(bo.gaps || []).map((g: any) => (
                <div key={g.stream} style={{ background: 'var(--c-bg-fffbeb)', border: '1px solid var(--c-bg-fde047)', color: 'var(--c-fg-92400e)', borderRadius: 8, padding: '8px 12px', fontSize: 12.5, marginBottom: 10, lineHeight: 1.6 }}>
                  <b>Not ingested:</b> {g.what}. {g.why} Import it via {g.how}.
                </div>
              ))}

              <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 16 }}>
                {groups.map(g => (
                  <div key={g.group} style={{ border: '1px solid var(--border)', borderRadius: 10, padding: '10px 14px', minWidth: 210 }}>
                    <div style={{ fontSize: 11, color: 'var(--text3)', textTransform: 'uppercase' }}>{g.label}</div>
                    <div style={{ fontSize: 21, fontWeight: 700, color: GROUP_TINT[g.group] }}>{fmt(g.total)}</div>
                    <div style={{ fontSize: 11, color: 'var(--text3)' }}>
                      1st month {fmt(g.m1)} · M2–M12 {fmt(g.m2_12)}{g.unsplit ? ` · unsplit ${fmt(g.unsplit)}` : ''}
                    </div>
                    {/* Four figures on this tile, so four links — the unsplit one only where the
                        server actually served a panel for it, which `dl` already decides. */}
                    <DrillTileLinks
                      drills={drill.dl(`group_${g.group}_total`, 'total',
                                       `group_${g.group}_m1`, '1st month',
                                       `group_${g.group}_m2_12`, 'M2–M12',
                                       `group_${g.group}_unsplit`, 'unsplit')}
                      open={drill.open} onToggle={drill.toggle} />
                  </div>
                ))}
              </div>

              {drill.panel && <DrillDownPanel panel={drill.panel} extraColumns={CELL_DRILL_COLUMNS} />}

              <div className="table-wrapper" style={{ border: '1px solid var(--border)', borderRadius: 10,  marginBottom: 14 }}>
                <table style={{ borderCollapse: 'collapse', width: '100%' }}>
                  <thead>
                    <tr>
                      <th style={thL}>Money</th>
                      <th style={thL}>What decides the month</th>
                      {pivot === 'legs'
                        ? legCols.map(k => <th key={k} style={th}>{legHead(k)}</th>)
                        : periods.map(p => <th key={p} style={th}>{shortP(p)}</th>)}
                      <th style={{ ...th, fontWeight: 700 }}>Total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {groups.map(g => (
                      <Fragment key={g.group}>
                        {streams.filter(s => s.in_total && s.group === g.group).map(s => (
                          <tr key={s.key} style={{ borderTop: '1px solid var(--border)' }}>
                            <td style={{ ...tdL, fontWeight: 600 }}>
                              {/* A stream's own Total is a reported figure, so it opens to its months.
                                  The panel renders above, below the tile strip — one open at a time. */}
                              {panels[`stream_${s.key}_total`] && (
                                <DrillToggle open={drill.isOpen(`stream_${s.key}_total`)}
                                  onClick={() => drill.toggle(`stream_${s.key}_total`)}
                                  label="months behind this total" />
                              )}
                              {s.label}
                            </td>
                            <td style={{ ...tdL, color: 'var(--text3)', fontSize: 11, maxWidth: 320, whiteSpace: 'normal' }}>{s.splits_on}</td>
                            {pivot === 'legs'
                              ? legCols.map(k => (
                                <td key={k} style={{ ...td, color: k === 'unsplit' && s.legs?.[k] ? 'var(--c-fg-b45309)' : undefined }}>
                                  {s.legs?.[k] ? fmt(s.legs[k]) : '·'}
                                </td>))
                              : periods.map(p => (
                                <td key={p} style={td}>{s.periods[p]?.total ? fmt(s.periods[p].total) : '·'}</td>))}
                            <td style={{ ...td, fontWeight: 700 }}>{fmt(s.total)}</td>
                          </tr>
                        ))}
                        <tr style={{ borderTop: '1px solid var(--border)', background: 'var(--surface2)' }}>
                          <td style={{ ...tdL, fontWeight: 700, color: GROUP_TINT[g.group] }} colSpan={2}>{g.label} — total</td>
                          {pivot === 'legs'
                            ? legCols.map(k => <td key={k} style={{ ...td, fontWeight: 600 }}>{g.legs?.[k] ? fmt(g.legs[k]) : '·'}</td>)
                            : periods.map(p => <td key={p} style={{ ...td, fontWeight: 600 }}>{g.by_period?.[p] ? fmt(g.by_period[p]) : '·'}</td>)}
                          <td style={{ ...td, fontWeight: 700 }}>{fmt(g.total)}</td>
                        </tr>
                      </Fragment>
                    ))}
                    {refStreams.map(s => (
                      <tr key={s.key} style={{ borderTop: '2px solid var(--border)', background: 'var(--c-bg-fffbeb)' }}>
                        <td style={{ ...tdL, fontWeight: 600, color: 'var(--c-fg-92400e)' }}>
                          {/* A cross-check row sits in no total, and its own figure still opens — a
                              figure on the screen is a figure that opens. */}
                          {panels[`stream_${s.key}_total`] && (
                            <DrillToggle open={drill.isOpen(`stream_${s.key}_total`)}
                              onClick={() => drill.toggle(`stream_${s.key}_total`)}
                              label="months behind this total" />
                          )}
                          {s.label} <span style={{ fontSize: 10, fontWeight: 500 }}>(cross-check — in no total)</span>
                        </td>
                        <td style={{ ...tdL, color: 'var(--text3)', fontSize: 11, maxWidth: 320, whiteSpace: 'normal' }}>{s.splits_on}</td>
                        {pivot === 'legs'
                          ? legCols.map(k => <td key={k} style={{ ...td, color: 'var(--c-fg-92400e)' }}>{s.legs?.[k] ? fmt(s.legs[k]) : '·'}</td>)
                          : periods.map(p => <td key={p} style={{ ...td, color: 'var(--c-fg-92400e)' }}>{s.periods[p]?.total ? fmt(s.periods[p].total) : '·'}</td>)}
                        <td style={{ ...td, fontWeight: 700, color: 'var(--c-fg-92400e)' }}>{fmt(s.total)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div style={{ fontSize: 11.5, color: 'var(--text3)', lineHeight: 1.6, marginBottom: 14, maxWidth: 1040 }}>
                {bo.basis}
                {namedUnsplit && (
                  <> The Unsplit figure on <b>{namedUnsplit.label}</b> is{' '}
                    {(namedUnsplit.meta!.unsplit_fields || []).map(f => f.replace(/_/g, ' ')).join(', ')} — the
                    carrier states those as their own figures, so they are not first-month commission. They are
                    still inside the Total on the right, which is why the 1st Month figure here equals what the
                    carrier portal calls Commissions Paid.</>
                )}
              </div>

              {refStreams.length > 0 && (
                <div style={{ background: 'var(--c-bg-fffbeb)', border: '1px solid var(--c-bg-fde047)', color: 'var(--c-fg-92400e)', borderRadius: 8, padding: '10px 12px', fontSize: 12.5, marginBottom: 16, lineHeight: 1.7 }}>
                  <b>Two different “residual” readings, and they are not the same money.</b> {bo.divergence_note}
                  {typeof airtime?.meta?.airtime_on_residual_orders === 'number' && (
                    <> Of the airtime margin above, <b>{fmt(airtime.meta.airtime_on_residual_orders)}</b> sits on
                      residual-order lines — that is exactly where the two readings overlap.</>
                  )}
                </div>
              )}

              {/* ═══ PER STORE — "i need a reporting per store of much we ahve received" (owner
                   2026-12-20). One row per store, the months side by side and the rung ladder the
                   DATA carries. Σ(stores) ties to the group total; a month where it does not is said
                   so on the month rather than smoothed over. ═══ */}
              <div style={{ border: '1px solid var(--border)', borderRadius: 10, padding: 12, marginBottom: 18 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', marginBottom: 8 }}>
                  <div style={{ fontSize: 13, fontWeight: 600 }}>🏬 What each store received</div>
                  {axisGroups.length > 1 && (
                    <select style={inp} value={axis?.group || ''} onChange={e => setSxGroup(e.target.value)}>
                      {axisGroups.map(g => (
                        <option key={g} value={g}>{storeAxes[g]?.label || g}</option>
                      ))}
                    </select>
                  )}
                  {sxLoading && <span className="spinner" style={{ width: 14, height: 14 }} />}
                  {axis && !axis.all_ties && (
                    <span style={{ fontSize: 11.5, color: 'var(--c-fg-9a3412)' }}>
                      Some months do not re-sum to the company figure — see the per-month note below.
                    </span>
                  )}
                </div>
                {sxLoading && !axis ? (
                  <div style={{ fontSize: 12.5, color: 'var(--text2)' }}>Reading the per-store grain…</div>
                ) : !axis || !axis.rows.length ? (
                  <div style={{ fontSize: 12.5, color: 'var(--text2)', lineHeight: 1.7 }}>
                    No money in this window could be placed on a store.{' '}
                    {(sx?.notes || []).join(' ')}
                  </div>
                ) : (
                  <div className="table-wrapper">
                    <table style={{ borderCollapse: 'collapse', width: '100%' }}>
                      <thead>
                        <tr style={{ borderBottom: '2px solid var(--border)' }}>
                          <th style={thL}>Store</th>
                          <th style={thL}>Market</th>
                          {axisMonths.map(p => (
                            <th key={p} style={th}>
                              {shortP(p)}{partials.includes(p) ? ' *' : ''}
                            </th>
                          ))}
                          {axisRungs.map(k => (
                            <th key={k} style={{ ...th, color: 'var(--text2)' }}>
                              {axis.ladder_labels?.[k] || legHead(k)}
                            </th>
                          ))}
                          <th style={th}>Total</th>
                          <th style={th}>Change</th>
                          <th style={thL}>Fell hardest</th>
                        </tr>
                      </thead>
                      <tbody>
                        {axis.rows.map(r => (
                          <tr key={r.store_key || 'unattributed'} style={{ borderBottom: '1px solid var(--border)' }}>
                            <td style={{ ...tdL, fontWeight: r.unattributed ? 400 : 600,
                                         color: r.unattributed ? 'var(--c-fg-9a3412)' : undefined }}>
                              {r.unattributed ? (sx?.unattributed_label || r.store) : r.store}
                              {r.store_code ? <span style={{ color: 'var(--text3)', fontWeight: 400 }}> · {r.store_code}</span> : null}
                            </td>
                            <td style={tdL}>{r.market || '—'}</td>
                            {axisMonths.map(p => (
                              <td key={p} style={{ ...td, color: partials.includes(p) ? 'var(--text3)' : undefined }}>
                                {fmt(r.months?.[p]?.total || 0)}
                              </td>
                            ))}
                            {axisRungs.map(k => (
                              <td key={k} style={{ ...td, color: 'var(--text2)' }}>{fmt(r.ladder?.[k] || 0)}</td>
                            ))}
                            <td style={{ ...td, fontWeight: 600 }}>{fmt(r.total)}</td>
                            <td style={{ ...td, color: r.delta == null ? 'var(--text3)'
                                         : r.delta < 0 ? 'var(--c-fg-9a3412)' : 'var(--c-fg-065f46)' }}>
                              {r.delta == null ? '—' : fmt(r.delta)}
                            </td>
                            <td style={{ ...tdL, fontSize: 12 }}>
                              {r.worst_rung ? `${r.worst_rung.label} ${fmt(r.worst_rung.delta)}` : '—'}
                            </td>
                          </tr>
                        ))}
                        <tr style={{ borderTop: '2px solid var(--border)', fontWeight: 700 }}>
                          <td style={tdL}>{axis.totals.store}</td>
                          <td style={tdL} />
                          {axisMonths.map(p => (
                            <td key={p} style={td}>{fmt(axis.totals.months?.[p]?.total || 0)}</td>
                          ))}
                          {axisRungs.map(k => (
                            <td key={k} style={td}>{fmt(axis.totals.ladder?.[k] || 0)}</td>
                          ))}
                          <td style={td}>{fmt(axis.totals.total)}</td>
                          <td style={td} />
                          <td style={tdL} />
                        </tr>
                      </tbody>
                    </table>
                  </div>
                )}
                <div style={{ fontSize: 11.5, color: 'var(--text3)', lineHeight: 1.6, marginTop: 8, maxWidth: 1040 }}>
                  {sx?.store_basis}
                  {partials.length > 0 && <> <b>*</b> {partials.join(', ')} {partials.length > 1 ? 'have' : 'has'} not
                    finished, so {partials.length > 1 ? 'they are' : 'it is'} shown but left out of every change figure.</>}
                  {axis && Object.entries(axis.ties).filter(([, v]) => !v.ok).map(([p, v]) => (
                    <div key={p} style={{ color: 'var(--c-fg-9a3412)' }}>
                      {p}: the stores add to {fmt(v.shown)} against a company figure of {fmt(v.company)} —
                      a difference of {fmt(v.gap)} that no store could be given.
                    </div>
                  ))}
                  {(sx?.store_picks?.unbound || []).length > 0 && (
                    <div style={{ color: 'var(--c-fg-9a3412)' }}>
                      Picked but not matched to any store this company has declared:{' '}
                      {(sx?.store_picks?.unbound || []).join(', ')} — nothing was selected for it.
                    </div>
                  )}
                  {Object.keys(storeStreams).length > 0 && (
                    <> Each store&apos;s figure is the sum of the streams above that belong to this group.</>
                  )}
                </div>
              </div>

              {periods.length > 1 && (
                <div className="card" style={{ padding: '12px 12px 6px', marginBottom: 20 }}>
                  <div style={{ fontSize: 13, fontWeight: 600, paddingLeft: 6 }}>
                    📈 What we made — last {periods.length} months
                    {filt.markets.length ? ` · ${filt.markets.join(', ')}` : ''}
                    {filt.stores.length ? ` · ${filt.stores.length} store(s)` : ''}
                  </div>
                  <TrendChart data={trendData} height={230}
                    series={[
                      { key: 'm1', name: '1st month', color: 'var(--c-fg-16a34a)', money: true },
                      { key: 'm2_12', name: 'M2–M12', color: 'var(--c-fg-2e75b6)', money: true },
                      ...groups.filter(g => g.group === 'residual').map(g => ({
                        key: g.group, name: g.label, color: 'var(--c-fg-f59e0b)', money: true, dashed: true,
                      })),
                    ]} />
                </div>
              )}

              <div style={{ fontSize: 11, color: 'var(--text3)' }}>
                Rules in use: {(bo.config?.resolved_from || '').replace(/_/g, ' ')}
                {bo.carrier_mode ? ` · carrier mode: ${bo.carrier_mode}` : ''}
                {bo.config?.label_overrides ? ` · ${bo.config.label_overrides} label override(s)` : ''}
                {bo.config?.mi_split_by_activation === false ? ' · residual split off' : ''}
                {' · '}<a href="/commcalc/gp" style={{ color: 'var(--accent,var(--c-fg-2563eb))' }}>Gross Profit</a>
                {' · '}<a href="/commcalc/ma-overview-recon" style={{ color: 'var(--accent,var(--c-fg-2563eb))' }}>MA Overview cross-check</a>
                {' · '}<a href="/commcalc/commission-ledger" style={{ color: 'var(--accent,var(--c-fg-2563eb))' }}>Commission Ledger</a>
              </div>
            </>
          )}
        </>
      )}

      {/* ═══════════════ TAB 3 — WHICH COHORT PAID (owner ask 2026-12-22, §COMMCALC-140) ═══════════
          OWNER: "i need to see in teh m2-m6 columns the amount of money paid for the activations done
          in the previous months, for a given store". The M1…M6 columns on the other tab are summed
          over the WHOLE window, so one column reads as one month's pay when it is as many cohorts'
          pay as the window is long. Here every cell names the activation month that earned it and
          carries the EXPECTED figure from this company's own declared schedule beside the received
          one. Nothing is re-derived: the received money is tab 1's own, folded by the server. */}
      {tab === 'cohort' && (
        <>
          <StandardFilterBar
            value={filt}
            onChange={setFilt}
            periodMode="none"
            show={{ period: false, stores: true, markets: true, reps: false }}
            optionsUrl={`/api/v1/core/filter-options?org_id=${ORG_ID}`}
            right={
              <>
                <label style={{ fontSize: 12, color: 'var(--text2)' }}>Window</label>
                <select style={inp} value={win} onChange={e => setWin(Number(e.target.value))}>
                  {[3, 6, 12, 24].map(m => <option key={m} value={m}>last {m} months to {period}</option>)}
                </select>
                <select style={inp} value={cohortView}
                        onChange={e => setCohortView(e.target.value as 'payment' | 'cohort')}>
                  <option value="payment">Rows: month the money arrived</option>
                  <option value="cohort">Rows: month the lines activated</option>
                </select>
                <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={loadCohort}>↻ Refresh</button>
                <ReportExportBar
                  title={`Commission received by activation cohort — ${(co?.periods || [])[0] || ''} to ${period}`}
                  subtitle={co?.basis}
                  filename={`commission_cohort_${(period || '').replace(/\W+/g, '_').toLowerCase()}`}
                  columns={cohortSheetCols}
                  rows={cohortSheetRows}
                  filters={filt}
                />
              </>
            }
          />

          {coLoading ? (
            <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}><div className="spinner" /></div>
          ) : !co ? (
            <div style={{ border: '1px solid var(--border)', borderRadius: 10, padding: 16, fontSize: 13, color: 'var(--text2)' }}>
              Nothing to show for this window yet.
            </div>
          ) : (
            <>
              <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 13, margin: '0 0 12px', maxWidth: 1040, lineHeight: 1.6 }}>
                {co.basis}
              </p>
              {co.ties && co.ties.ok === false && (
                <div style={{ background: 'var(--c-bg-fef2f2)', border: '1px solid var(--c-bg-fca5a5)', color: 'var(--c-fg-991b1b)', borderRadius: 8, padding: '8px 12px', fontSize: 13, marginBottom: 12, fontWeight: 600 }}>
                  ⚠ These cohort cells do not re-sum to the per-store figures they came from
                  ({fmt(co.ties.gap)} out) — treat this view as unreliable and report it.
                </div>
              )}
              {(co.notes || []).map((n: string) => (
                <div key={n} style={{ background: 'var(--c-bg-fff7ed)', border: '1px solid var(--c-bg-fdba74)', color: 'var(--c-fg-9a3412)', borderRadius: 8, padding: '8px 12px', fontSize: 12.5, marginBottom: 10, lineHeight: 1.6 }}>⚠ {n}</div>
              ))}
              {/* WHAT THE EXPECTED FIGURE IS MADE OF, in the server's own words — about half of the
                  trailing ladder is incentive funding the carrier may withdraw on notice, and a
                  single "expected" figure reports it as owed (§COMMCALC-141). Neither sentence is
                  re-worded here: the notice period is the company's declaration, not the browser's. */}
              {co.withdrawable_note && (
                <div style={{ background: 'var(--c-bg-fffbeb)', border: '1px solid var(--c-bg-fde047)', color: 'var(--c-fg-92400e)', borderRadius: 8, padding: '8px 12px', fontSize: 12.5, marginBottom: 10, lineHeight: 1.6 }}>
                  <b>Not all of this is owed.</b> {co.withdrawable_note}
                </div>
              )}
              {co.unstated_kind_note && (
                <div style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 8, padding: '8px 12px', fontSize: 12.5, marginBottom: 10, lineHeight: 1.6 }}>
                  {co.unstated_kind_note}
                </div>
              )}
              {co.declaration && !co.declaration.declared && (
                <div style={{ background: 'var(--c-bg-fffbeb)', border: '1px solid var(--c-bg-fde047)', color: 'var(--c-fg-92400e)', borderRadius: 8, padding: '8px 12px', fontSize: 12.5, marginBottom: 10, lineHeight: 1.6 }}>
                  <b>No schedule declared.</b> {co.declaration.note}
                </div>
              )}

              <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 14 }}>
                {[['Received (all cells)', co.totals?.received, 'var(--c-fg-065f46)'],
                  ['Received where a rate is declared', co.totals?.received_compared, 'var(--c-fg-1d4ed8)'],
                  ['Expected on those cells', co.totals?.expected, 'var(--c-fg-6d28d9)'],
                  // THE TWO HALVES OF "EXPECTED", because they are two different claims about money:
                  // one the agreement obliges the carrier to pay, one it may stop paying on notice.
                  ['Of that, owed under the agreement', co.totals?.contractual_total, 'var(--c-fg-065f46)'],
                  [co.withdrawable_notice_days != null
                    ? `Of that, withdrawable on ${co.withdrawable_notice_days} days' notice`
                    : 'Of that, withdrawable on notice', co.totals?.withdrawable_total, 'var(--c-fg-9a3412)'],
                  ...(co.totals?.unstated_total
                    ? [['Of that, promise unstated', co.totals?.unstated_total, 'var(--text2)'] as const]
                    : [])].map(([l, v, c]) => (
                  <div key={String(l)} style={{ border: '1px solid var(--border)', borderRadius: 10, padding: '10px 14px', minWidth: 210 }}>
                    <div style={{ fontSize: 11, color: 'var(--text3)', textTransform: 'uppercase' }}>{String(l)}</div>
                    <div style={{ fontSize: 21, fontWeight: 700, color: String(c) }}>
                      {v === null || v === undefined ? '—' : fmt(Number(v))}
                    </div>
                  </div>
                ))}
                <div style={{ border: '1px solid var(--border)', borderRadius: 10, padding: '10px 14px', minWidth: 210 }}>
                  <div style={{ fontSize: 11, color: 'var(--text3)', textTransform: 'uppercase' }}>Realisation</div>
                  <div style={{ fontSize: 21, fontWeight: 700, color: 'var(--c-fg-9a3412)' }}>
                    {co.totals?.realisation === null || co.totals?.realisation === undefined
                      ? '—' : `${co.totals.realisation}%`}
                  </div>
                  <div style={{ fontSize: 11, color: 'var(--text3)' }}>
                    {co.totals?.cells_compared ?? 0} of {co.totals?.cells ?? 0} cells comparable
                    {co.totals?.withdrawable_share != null
                      ? ` · ${co.totals.withdrawable_share}% of the expected figure can be withdrawn`
                      : ''}
                  </div>
                </div>
              </div>

              <div className="table-wrapper" style={{ border: '1px solid var(--border)', borderRadius: 10, marginBottom: 12 }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 900 }}>
                  <thead>
                    <tr style={{ borderBottom: '1px solid var(--border)' }}>
                      <th style={thL}>Store</th>
                      <th style={thL}>{cohortView === 'payment' ? 'Money arrived' : 'Lines activated'}</th>
                      {cohortRungs.map(k => <th key={k} style={th}>{co.rung_labels?.[k] || k}</th>)}
                      <th style={th}>Received</th>
                      <th style={th}>Expected</th>
                      <th style={th}>Realisation</th>
                    </tr>
                  </thead>
                  <tbody>
                    {cohortRows.map((r, i) => (
                      <tr key={`${r.store_key}-${i}`} style={{ borderBottom: '1px solid var(--border)' }}>
                        <td style={tdL}>{r.unattributed ? (co.unattributed_label || r.store) : r.store}
                          {r.market ? <span style={{ color: 'var(--text3)', fontSize: 11 }}> · {r.market}</span> : null}</td>
                        <td style={tdL}>{cohortView === 'payment'
                          ? shortP(String(r.payment_period || ''))
                          : (r.activation_month_label || r.activation_month || '—')}</td>
                        {cohortRungs.map(k => {
                          const c = r.rungs?.[k]
                          if (!c) return <td key={k} style={td}>—</td>
                          const other = cohortView === 'payment' ? c.activation_month : c.payment_period
                          return (
                            <td key={k} style={td} title={c.why ? (co.why_text?.[c.why] || c.why) : ''}>
                              <div>{fmt(c.received)}</div>
                              <div style={{ fontSize: 10.5, color: 'var(--text3)' }}>
                                {other || 'no month'}{c.expected !== null && c.expected !== undefined
                                  ? ` · of ${fmt(c.expected)}` : ' · no rate'}
                              </div>
                              {/* HOW MUCH OF THIS CELL'S EXPECTATION IS SAFE. Shown only where some
                                  of it is not: a promise nobody needs to read trains a reader to
                                  ignore the ones that matter. */}
                              {c.withdrawable ? (
                                <div style={{ fontSize: 10.5, color: 'var(--c-fg-9a3412)' }}
                                     title={co.withdrawable_note || ''}>
                                  {fmt(c.withdrawable)} can be withdrawn
                                  {co.withdrawable_notice_days != null
                                    ? ` on ${co.withdrawable_notice_days} days' notice` : ' on notice'}
                                </div>
                              ) : null}
                              {c.unstated ? (
                                <div style={{ fontSize: 10.5, color: 'var(--text3)' }}
                                     title={co.unstated_kind_note || ''}>
                                  {fmt(c.unstated)} — nobody has said if it is owed
                                </div>
                              ) : null}
                              {c.realisation !== null && c.realisation !== undefined && (
                                <div style={{ fontSize: 10.5, fontWeight: 600,
                                              color: c.realisation < 80 ? 'var(--c-fg-9a3412)' : 'var(--c-fg-065f46)' }}>
                                  {c.realisation}%
                                </div>
                              )}
                            </td>
                          )
                        })}
                        <td style={{ ...td, fontWeight: 600 }}>{fmt(r.received)}</td>
                        <td style={td}>{r.expected === null || r.expected === undefined ? '—' : fmt(r.expected)}</td>
                        <td style={td}>{r.realisation === null || r.realisation === undefined ? '—' : `${r.realisation}%`}</td>
                      </tr>
                    ))}
                    {!cohortRows.length && (
                      <tr><td style={tdL} colSpan={cohortRungs.length + 5}>
                        No trailing payments in this window for the stores selected.
                      </td></tr>
                    )}
                  </tbody>
                </table>
              </div>

              {/* THE LIMITS, NAMING THE CELLS THEY TOUCH — a limit in the abstract is decoration. */}
              {(co.limits || []).map(l => (
                <div key={l.limit} style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 8, padding: '8px 12px', fontSize: 12.5, marginBottom: 8, lineHeight: 1.6 }}>
                  <b>{l.cells} cell{l.cells === 1 ? '' : 's'} · {fmt(l.received)}</b> — {l.note}
                  {l.months?.length ? <span style={{ color: 'var(--text3)' }}> Months: {l.months.join(', ')}.</span> : null}
                </div>
              ))}
              <div style={{ background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 8, padding: '8px 12px', fontSize: 12.5, marginBottom: 8, lineHeight: 1.6 }}>
                {co.line_match_note}
              </div>
              <div style={{ fontSize: 11, color: 'var(--text3)' }}>
                {co.declaration?.declared
                  ? `Schedule: ${(co.declaration.ladders || []).map(l => `${l.component || 'declared'} M${l.first_rung}–M${l.last_rung} @ ${l.value}${l.rate_type === 'pct_mrc' ? ' of list MRC' : ' flat'}${l.commission_kind_label ? ` — ${l.commission_kind_label}` : ''}`).join(' · ')}`
                  : 'No schedule declared for this company.'}
                {co.first_activation_month ? ` · activation statement starts ${co.first_activation_month}` : ''}
              </div>
            </>
          )}
        </>
      )}

      {/* ═══════════════ TAB 2 — MAP A LABEL (behaviour unchanged) ═══════════════ */}
      {tab === 'map' && (
        <>
          <p style={{ color: 'var(--text3)', fontSize: 12, marginBottom: 12, maxWidth: 980, lineHeight: 1.6 }}>
            Most carrier labels say which month they are (&ldquo;… - Month 3&rdquo;) and are sorted automatically. The
            ones that don&apos;t sit in <b>Unsplit</b> until you decide here; nothing is guessed. This never changes
            what anyone is paid — it only decides which column money the company already received is shown in.
          </p>

          {(!ready || !mapReady) && (
            <div style={{ background: 'var(--c-bg-fff7ed)', border: '1px solid var(--c-bg-fdba74)', color: 'var(--c-fg-9a3412)', borderRadius: 8, padding: '8px 12px', fontSize: 13, marginBottom: 12 }}>
              The full history and saved overrides are not available yet: the page shows the most recent month only
              and the split falls back to the built-in rules (which already handle every label that names its own
              month). <SetupNotice detail="274_commission_leg_split.sql" />
            </div>
          )}

          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 16 }}>
            {['m1', 'trailing', 'unsplit'].map(b => (
              <div key={b} style={{ border: '1px solid var(--border)', borderRadius: 10, padding: '10px 14px', minWidth: 170 }}>
                <div style={{ fontSize: 11, color: 'var(--text3)', textTransform: 'uppercase' }}>{LEG_LABEL[b]}</div>
                <div style={{ fontSize: 20, fontWeight: 700, color: LEG_TINT[b] }}>{fmt(tot(b))}</div>
                <div style={{ fontSize: 11, color: 'var(--text3)' }}>{rows.filter(r => r.bucket === b).length} label(s)</div>
              </div>
            ))}
          </div>

          {unsplitTotal !== 0 && (
            <div style={{ background: 'var(--c-bg-fffbeb)', border: '1px solid var(--c-bg-fde047)', color: 'var(--c-fg-92400e)', borderRadius: 8, padding: '8px 12px', fontSize: 13, marginBottom: 14, lineHeight: 1.6 }}>
              <b>{fmt(unsplitTotal)}</b> is sitting in Unsplit. Those labels never state a month-of-life, so the
              reports show them separately instead of quietly folding them into one of the two columns. Pick a leg
              below and they move.
            </div>
          )}

          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', marginBottom: 12 }}>
            <label style={{ fontSize: 13, color: 'var(--text2)' }}>Window</label>
            <select style={inp} value={months} onChange={e => setMonths(Number(e.target.value))}>
              {[1, 3, 6, 12].map(m => <option key={m} value={m}>last {m} month{m > 1 ? 's' : ''} to {period}</option>)}
            </select>
            <input style={{ ...inp, width: 220 }} placeholder="find a label…" value={q} onChange={e => setQ(e.target.value)} />
            <label style={{ fontSize: 13, color: 'var(--text2)', display: 'flex', alignItems: 'center', gap: 6 }}>
              <input type="checkbox" checked={onlyUnsplit} onChange={e => setOnlyUnsplit(e.target.checked)} />
              only the ones needing a decision
            </label>
            <div style={{ flex: 1 }} />
            <ReportExportBar
              title={`Carrier labels by leg — ${period}`}
              filename={`commission_leg_labels_${(period || '').replace(/\W+/g, '_').toLowerCase()}`}
              columns={[
                { header: 'Carrier label', field: 'label', get: (r: any) => r.label },
                { header: 'Where it comes from', field: 'sources', get: (r: any) => (r.sources || []).join(' · ') },
                { header: 'Lines', field: 'lines', get: (r: any) => r.lines },
                { header: 'Amount', field: 'amount', money: true, get: (r: any) => r.amount },
                { header: 'Leg', field: 'bucket', get: (r: any) => LEG_LABEL[r.bucket] || r.bucket },
                { header: 'Month', field: 'leg_month', get: (r: any) => r.leg_month ?? '' },
                { header: 'Why', field: 'why', get: (r: any) => WHY_TEXT[r.why] || r.why },
              ]}
              rows={shown}
            />
            <button style={{ ...inp, cursor: 'pointer' }} onClick={load}>↻ Refresh</button>
          </div>

          {loading ? (
            <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}><div className="spinner" /></div>
          ) : shown.length === 0 ? (
            <div style={{ color: 'var(--text3)', fontSize: 13, lineHeight: 1.7, maxWidth: 900 }}>
              No carrier commission labels in this window. Labels come from the processor&apos;s Commission
              Payment Detail and Comprehensive Compensation reports
              {activeCarrier === 'total'
                ? <>; a Total-processor tenant has none — its leg is the COLUMN on the processor&apos;s
                  commission export, which needs no mapping.</>
                : '.'} See <b>💰 What we made</b>.
            </div>
          ) : (
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
              <thead>
                <tr style={{ textAlign: 'left', color: 'var(--text3)', fontSize: 11, textTransform: 'uppercase' }}>
                  <th style={{ padding: '6px 8px' }}>Carrier label</th>
                  <th style={{ padding: '6px 8px' }}>Where it comes from</th>
                  <th style={{ padding: '6px 8px', textAlign: 'right' }}>Lines</th>
                  <th style={{ padding: '6px 8px', textAlign: 'right' }}>Amount</th>
                  <th style={{ padding: '6px 8px' }}>Leg</th>
                  <th style={{ padding: '6px 8px' }}>Why</th>
                </tr>
              </thead>
              <tbody>
                {shown.map(r => (
                  <tr key={r.label} style={{ borderTop: '1px solid var(--border)', background: r.bucket === 'unsplit' ? 'var(--c-bg-fffbeb)' : undefined }}>
                    <td style={{ padding: '5px 8px', fontWeight: 500 }}>{r.label}</td>
                    <td style={{ padding: '5px 8px', color: 'var(--text3)', fontSize: 11 }}>
                      {r.sources.map(x => x === 'payment_detail' ? 'Processor Payment Detail' : x === 'comp_report' ? 'Comprehensive Comp' : x).join(' · ')}
                      {r.categories.length ? ` · ${r.categories.join(', ')}` : ''}
                    </td>
                    <td style={{ padding: '5px 8px', textAlign: 'right' }}>{r.lines.toLocaleString()}</td>
                    <td style={{ padding: '5px 8px', textAlign: 'right', fontWeight: 600 }}>{fmt(r.amount)}</td>
                    <td style={{ padding: '5px 8px' }}>
                      <select style={{ ...inp, padding: '2px 6px', fontSize: 12, color: LEG_TINT[r.bucket], fontWeight: 600 }}
                        value={r.overridden ? r.bucket : ''}
                        onChange={e => setBucket(r.label, e.target.value)}>
                        <option value="">Automatic — {LEG_LABEL[r.bucket]}</option>
                        <option value="m1">1st Month</option>
                        <option value="trailing">M2–M12</option>
                        <option value="unsplit">Leave unsplit</option>
                      </select>
                    </td>
                    <td style={{ padding: '5px 8px', color: 'var(--text3)', fontSize: 11 }}>
                      {WHY_TEXT[r.why] || r.why}{r.leg_month ? ` · month ${r.leg_month}` : ''}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          {(resolved || cfg?.resolved) && (
            <details style={{ border: '1px solid var(--border)', borderRadius: 10, background: 'var(--surface)', padding: 12, marginTop: 20 }}>
              <summary style={{ cursor: 'pointer', fontWeight: 700, fontSize: 14 }}>⚙️ How each money source is split</summary>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5, marginTop: 10 }}>
                <tbody>
                  {((resolved || cfg?.resolved)?.sources || []).map((s: any) => (
                    <tr key={s.source} style={{ borderTop: '1px solid var(--border)' }}>
                      <td style={{ padding: '5px 8px', fontWeight: 600, width: '38%' }}>{s.source}</td>
                      <td style={{ padding: '5px 8px', color: 'var(--text2)' }}>{s.splits_on}</td>
                      <td style={{ padding: '5px 8px', color: s.splittable ? 'var(--c-fg-065f46)' : 'var(--c-fg-9a3412)', fontWeight: 600 }}>
                        {s.splittable ? 'splittable' : 'not splittable from this source'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 8, lineHeight: 1.6 }}>
                Rules in use: <b>{(resolved || cfg?.resolved)?.resolved_from?.replace(/_/g, ' ')}</b>
                {cfg?.carrier_mode ? ` · carrier mode: ${cfg.carrier_mode}` : ''}
                {' · '}money whose source states no month goes to <b>{LEG_LABEL[(resolved || cfg?.resolved)?.unlabeled_bucket] || 'Unsplit'}</b>.
                <br />
                Note: the processor&apos;s Commission Payment Detail export carries an &ldquo;Activation Date&rdquo; column, but the
                carrier ships it empty — so the month written into the payment type is the only activation month that
                source actually gives us. Residual (MI/ATU) is different: it carries a real activation date, so it is
                split by date.
              </div>
            </details>
          )}
        </>
      )}
    </div>
  )
}
