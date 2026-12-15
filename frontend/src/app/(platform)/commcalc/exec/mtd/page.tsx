'use client'
import { useState, useEffect, useCallback, useMemo } from 'react'
import PageIntro from '@/components/PageIntro'
import NarrativeBanner from '@/components/NarrativeBanner'
import Link from 'next/link'
import { api, fmt, getActiveOrg, localToday } from '@/lib/client'
import { usePeriod } from '@/lib/period-context'
import StandardFilterBar from '@/components/StandardFilterBar'
import { emptyStandardFilter, type StandardFilterValue } from '@/lib/standard-filters'
// THE TARGET COLUMNS AND THE BOX COLUMN's two rules, in one pure home (§COMMCALC-126).
import {
  boxDeclarationFitsNothing, boxValue, boxesAreDeclared, targetCell,
  type BoxVocabulary, type TargetsPayload,
} from '@/lib/summary-targets'
import type { StoreOpt } from '@/lib/market-store-cascade'
import DataGrid from '@/components/DataGrid'
import ReportExportBar, { type ExportColumn } from '@/components/ReportExportBar'
import { useActiveCarrier } from '@/lib/auth-context'
import { useReportLabels, usePosTerm } from '@/lib/report-labels'
import ReportLabelSettings from '@/components/ReportLabelSettings'
import ScreenLink, { SCREENS, type ScreenKey } from '@/components/ScreenLink'
import { sourceLabel } from '@/lib/sourceLabels'
import DrillDownPanel, {
  DrillTileLinks, useDrillTile, type DrillExtraColumn, type DrillPanel, type DrillRow,
} from '@/components/DrillDownPanel'
import { agreesToTheCent } from '@/lib/drill-narrow'
import { twoPaneColumns, useNarrowViewport } from '@/lib/viewport'

// Super-admin org-resolution mitigation (same as the Sales Report page): reads carry the active tenant
// so a super-admin (whom the tenant middleware does NOT rewrite) reads the selected tenant, not the house
// org. No-op for normal users (the middleware overrides org_id to their membership) and when no tenant is
// selected. RULE FIVE (§3d): this page carries the SHARED <StandardFilterBar> — market -> store
// cascade with checkbox dropdowns (owner refinement 2026-08-04) + the employee multi-select — so it
// looks and behaves like every other report instead of carrying its own hand-rolled picker row.
const orgParam = () => { const o = getActiveOrg(); return o ? `&org_id=${encodeURIComponent(o)}` : '' }

// Executive MTD summary — replicates the POS "Month To Date Location / Employee Sales Report".
// Reads the org-corrected sales source (feed for the open month, raw_sales for a closed one) so it works
// for luxelink AND the house org with NO monthly upload. DISPLAY-ONLY.

// WHERE EACH FIGURE ON THE PINNED TOTAL ROW CAME FROM (index §CORE-17.3q). The server folds the
// store / employee rows into that row and serves one panel per figure out of the SAME fold, keyed
// `<tab>.<column>` so the two tabs can never be confused for one another. Declaration:
// commcalc/exec_month_drilldown.py.
//
// `lib/drill-narrow` IS DELIBERATELY NOT WIRED HERE, and harness_batch17_drilldown.py §F fails the
// build if it appears (§CORE-17.3o). EVERY filter on this page — the market/store cascade, the
// employee multi-select and the date range — is a QUERY PARAMETER applied server-side before
// anything is folded, and <DataGrid> renders `totalRow` exactly as served (it sorts and hides
// columns; it reduces nothing). So the server's fold already covers what is on screen.
//
// `Conv.` AND `APB` OFFER NO DRILL: both are ratios taken at the TOTAL from two other totals
// (§CORE-17.3h), and both of the totals each one divides do drill.
const DRILL_COLUMNS: DrillExtraColumn[] = [
  { header: 'Activations', get: (r: DrillRow) => String(r.fields?.['activations'] ?? '—'),
    sortValue: (r: DrillRow) => Number(r.fields?.['activations'] ?? 0) },
  { header: 'Accessory $', get: (r: DrillRow) => String(r.fields?.['accessory $'] ?? '—'),
    sortValue: (r: DrillRow) => Number(r.fields?.['accessory $'] ?? 0) },
]

// A metric-definition gap and the fix it admits of (§COMMCALC-99). `kind` is the SERVER's verdict:
//   'tokens'         — candidate words were measured in this tenant's own values; `proposal` is what
//                      an Apply writes and `preview` the lines it would then count.
//   'declare_absent' — not one candidate word occurs anywhere in this tenant's data, so no token can
//                      be right: either the tenant has no such line (mark it not applicable) or the
//                      feed carrying it was never uploaded. Both answers are offered; neither is
//                      taken for the tenant.
//   'disagreement'   — the detector and the suggester read "matched" differently. No button is shown:
//                      applying words measured over another slice fixes a question nobody asked.
type MetricFix = {
  kind: 'tokens' | 'declare_absent' | 'disagreement'
  candidates: { field: string; token: string; lines: number; samples: string[] }[]
  proposal: Record<string, string[]> | null
  preview: number | null
  rules: Record<string, string[]>
}
type MetricGap = {
  bucket: string; source: string; fix?: MetricFix
  unmatched_departments: [string, number][]; unmatched_categories: [string, number][]
}

const pct = (n: number) => `${((n || 0) * 100).toFixed(1)}%`
const n2 = (n: number) => Number(n || 0).toFixed(2)
const int = (n: number) => String(Math.round(n || 0))

export default function ExecMtdPage() {
  const { period } = usePeriod()
  // Active-carrier lens: the dealer-share tooltip's example names only the active carrier for a
  // dual-carrier tenant (single-carrier tenants keep the original "Boost 100%, Total 50%" example).
  const { activeCarrier } = useActiveCarrier()
  const [data, setData] = useState<any>(null)
  const [tab, setTab] = useState<'location' | 'employee'>('location')
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState<string | null>(null)
  const [showCfg, setShowCfg] = useState(false)
  const [showLabels, setShowLabels] = useState(false)
  // Carrier-aware column labels + banner terminology (owner 2026-09-02, mig 945): resolved server-side
  // as tenant override > house carrier preset > built-in default. colLabel falls back to the built-in
  // header below, so an org with no preset/override renders byte-identical to before.
  const { colLabel, bannerOn, reload: reloadLabels, pos } = useReportLabels()
  const [fresh, setFresh] = useState<any>(null)   // per-feed data freshness — surfaces a stalled ingest
  // ★ THE TARGET COLUMNS (owner ask 2026-12-15, §COMMCALC-126) ★ — fetched SEPARATELY from the counts
  // on purpose. The counts are a hot read and the goals an expensive one, so the table still paints
  // while the goals are in flight or unavailable, and the target columns then say they could not be
  // measured instead of reading as "nothing to go".
  const [tgt, setTgt] = useState<TargetsPayload | null>(null)
  // RULE FIVE standardized filters — one StandardFilterValue (store(s) / market(s) / rep(s)), applied
  // SERVER-SIDE. `period` is NOT part of it here: this page follows the global period selector in the
  // app header (usePeriod), and a second month control in the bar would give the user two competing
  // answers to "which month am I looking at".
  const [filt, setFilt] = useState<StandardFilterValue>(emptyStandardFilter())
  const selStores = filt.stores, selMarkets = filt.markets, selReps = filt.reps
  // DATE RANGE (owner 2026-08-11) — the bar's range mode writes the two bounds into `period`/`periodTo`
  // (the shared StandardFilterValue shape). They are sent to the SERVER, like every other filter on this
  // page, so the tables, the trending math and the exports narrow together instead of the table alone.
  const dFrom = filt.period || '', dTo = filt.periodTo || ''

  const load = useCallback(() => {
    if (!period) return
    setLoading(true); setErr(null)
    const qs = new URLSearchParams()
    // Send the BROWSER's local date, exactly like the Daily/Accessory Targets pages do. Without it the
    // MTD cut + trending divisor were resolved on the server's UTC clock, so after ~8pm ET the two
    // surfaces projected off a different "complete days elapsed" and could not agree.
    qs.set('today', localToday())
    if (dFrom) qs.set('date_from', dFrom)
    if (dTo) qs.set('date_to', dTo)
    selStores.forEach((s) => qs.append('stores', s))
    selMarkets.forEach((s) => qs.append('markets', s))
    selReps.forEach((s) => qs.append('reps', s))
    const q = qs.toString()
    api(`/api/v1/commcalc/exec-mtd/${encodeURIComponent(period)}?${q}${orgParam()}`)
      .then(setData).catch((e) => setErr(String(e?.message || e))).finally(() => setLoading(false))
  }, [period, selStores, selMarkets, selReps, dFrom, dTo])
  useEffect(() => { load() }, [load])

  // The goals for the SAME selection the counts were read for (the day range excepted: a target is a
  // month's figure, and a column that narrowed with the window would mean two things — see the
  // endpoint's own `basis`). Failures are swallowed: `tgt` stays null and every target cell is an
  // em-dash, which is what "not measured" looks like here.
  useEffect(() => {
    if (!period) return
    let alive = true
    const qs = new URLSearchParams()
    qs.set('today', localToday())
    selStores.forEach((x) => qs.append('stores', x))
    selMarkets.forEach((x) => qs.append('markets', x))
    selReps.forEach((x) => qs.append('reps', x))
    api(`/api/v1/commcalc/exec-mtd/${encodeURIComponent(period)}/targets?${qs.toString()}${orgParam()}`)
      .then((d) => { if (alive) setTgt(d) }).catch(() => { if (alive) setTgt(null) })
    return () => { alive = false }
  }, [period, selStores, selMarkets, selReps])

  // Data freshness — a stalled feed is why report numbers "freeze" on a date. Fetch once; show a banner
  // only when something is actually stale, so a healthy tenant sees nothing.
  useEffect(() => {
    api(`/api/v1/commcalc/ingest-freshness${orgParam() ? '?' + orgParam().slice(1) : ''}`)
      .then(setFresh).catch(() => setFresh(null))
  }, [])

  // Switching the MONTH in the app header drops a stale day-range. Without this, moving from July to
  // August while a July range is set would show an empty report whose emptiness is real but reads as a
  // bug — the range is scoped to the month the report is built from.
  useEffect(() => {
    setFilt((f) => (f.period || f.periodTo ? { ...f, period: '', periodTo: '' } : f))
  }, [period])

  // Options are computed by the backend from the UNFILTERED union (pick-don't-type over real data).
  // `stores_detail` carries each store's market, which is what the cascade narrows on; a backend that
  // predates it (or a store with no store_mapping row) still yields a usable flat list via the fallback.
  const opt = data?.filters || {}
  const storeOpts: string[] = opt.stores || []
  const repOpts: { id: string; label: string }[] = (opt.reps || []).map((r: string) => ({ id: r, label: r }))
  const cascadeStores: StoreOpt[] = useMemo(() => (
    (opt.stores_detail as any[] | undefined)?.map(s => ({ id: s.id, label: s.label, market: s.market })) ||
    storeOpts.map(s => ({ id: s, label: s, market: null }))
  ), [opt.stores_detail, storeOpts])
  // NARRATIVE BANNER (owner 2026-08-29). A deterministic "this MTD vs the same days last month" summary,
  // computed server-side from the SAME aggregation the table renders. It honours the store/market/rep
  // filters, but is SUPPRESSED while a custom date range is active — the narrative always compares whole
  // month-to-date windows, so pairing it with a slice of the month would be comparing two different things.
  const narrativeUrl = useMemo(() => {
    if (!period || dFrom || dTo) return null
    const qs = new URLSearchParams()
    qs.set('today', localToday())
    selStores.forEach((s) => qs.append('stores', s))
    selMarkets.forEach((s) => qs.append('markets', s))
    selReps.forEach((s) => qs.append('reps', s))
    return `/api/v1/commcalc/exec-mtd/${encodeURIComponent(period)}/narrative?${qs.toString()}${orgParam()}`
  }, [period, selStores, selMarkets, selReps, dFrom, dTo])

  const hasFilter = selStores.length > 0 || selMarkets.length > 0 || selReps.length > 0 || !!dFrom || !!dTo
  const clearFilters = () => setFilt(emptyStandardFilter())
  const src = data?.source || {}

  // ONE ROW'S GOAL, AND WHETHER A BOX MAY BE COUNTED AT ALL — both asked of `lib/summary-targets`,
  // the pure home proven by `prove_summary_targets.mjs`, so neither rule is re-stated per screen.
  // `tgtCell`'s first argument is the LABEL KEY of the table being built, never the tab on screen:
  // the export renders BOTH sheets in one pass.
  const tgtCell = useCallback((which: string, label: unknown, cat: string) =>
    targetCell(tgt, which, label, cat, period), [tgt, period])
  const boxVocab: BoxVocabulary | null = data?.box_vocabulary || null

  const active = tab === 'location' ? data?.by_location : data?.by_employee
  const labelKey = tab === 'location' ? 'store' : 'employee'
  const rows: any[] = active?.rows || []
  const total = active?.total || {}
  // THE PANELS FOR THE TAB ON SCREEN. The key carries the tab, so switching tabs switches which
  // population every panel is about rather than relabelling one. The offer rule is the shared gate:
  // a figure whose panel does not agree with the total row to the cent offers no drill and the grid
  // keeps its own number. The total is read THROUGH `data?.[tab key]?.total?.[c]` rather than through
  // the `total` local, which is a fresh object every render.
  const drillTab = tab === 'location' ? 'by_location' : 'by_employee'
  const drill = useDrillTile((data?.drilldown || {}) as Record<string, DrillPanel>,
    (k, p) => agreesToTheCent(p, (tab === 'location' ? data?.by_location : data?.by_employee)
      ?.total?.[k.slice(drillTab.length + 1)]))
  const tr = data?.trending || {}
  // What the SERVER actually did with the requested window (clamped / no overlap / undated lines it had
  // to drop). A backend that predates the range simply omits it -> {} -> the status line never renders.
  const dr = data?.date_range || {}
  // ACTIVATION-CLASSIFICATION GAP (mig 213/224). Total Activation counts only transactions whose Contract
  // Type resolves to an activation bucket; a Contract Type the tenant's map doesn't cover (e.g. Home
  // Internet / FiOS / Tablet activation labels) is silently EXCLUDED — the usual reason this total reads
  // LOWER than the POS MTD number. The backend returns the unrecognized labels + a human note; a
  // backend that predates this simply omits it -> {} -> the banner never renders. Fully-mapped tenant or
  // the house org -> note null -> hidden.
  const gaps = data?.classification_gaps || {}
  const unrecCts: { contract_type: string; transactions: number; lines: number }[] = gaps.unrecognized_contract_types || []

  // METRIC-DEFINITION COVERAGE (mig 962) — the per-LINE sibling of the banner above. A bucket whose
  // stored department/category tokens match NOTHING in this tenant's own data renders a column of
  // zeros with no error today; that is how "Bill Payment Qty" read ~0 on one tenant for months while
  // reading correctly on another (owner 2026-09-04). The backend names the department/category values
  // that DID occur, so the fix is one settings edit. A backend that predates this omits the key -> {}
  // -> the banner never renders; a normally-configured tenant returns no gaps -> hidden.
  const cov = data?.metric_coverage || {}
  // §COMMCALC-99 — EACH GAP CARRIES ITS OWN FIX. `fix.kind` is the server's verdict, folded by the ONE
  // home (exec_metric_defs.coverage_with_fixes) out of the suggester that measures candidate words in
  // THIS tenant's own values. This page DEREFERENCES that verdict; it must never re-derive one from
  // `candidates.length`, because a second answer to "what can be done here" is the copy that drifts
  // (harness_metric_gap_fixable.py §G5/G5b fails the build if it appears).
  const covGaps: MetricGap[] = cov.gaps || []
  // THE WAY BACK TO THE UPLOAD (owner 2026-09-20: "the data is not flowing into the exec mtd from wherever
  // it is uploaded — need to know where the data is uploaded"). The backend derives, from ONE home
  // (landing_identity), which fields this page needs, whether the period's rows are blank on ALL of them
  // (rows exist but nothing to count), and which report kinds FEED the tables it reads — each with the
  // page to upload it on. Rendered as links through ScreenLink; no href and no kind is spelled here.
  const landing: { tables: string[]; rows: number; needs: string[]; blank_fields: string[];
    feeds: { key: string; label: string; table: string; where: { screen: string; label: string; upload_types: string[] } }[]
    // 2.5a (owner 2026-09-21): THE activation-type predicate's own count over the same rows — rows exist,
    // the columns are there, but not one line could be told apart as an activation / upgrade / BYOD / port
    classified?: { scanned: number; activation_type_lines: number; activation_type_transactions: number; fields: string[]; source: string
      gate_open: boolean; rules_refused?: boolean; refused?: { class: string; token: string; ratio: number }[]
      note: string | null; map_at: { screen: string; step: string } } | null } | null = data?.landing || null
  const landingEmpty = !!landing && (landing.rows === 0 || (landing.blank_fields || []).length === (landing.needs || []).length) && (landing.needs || []).length > 0

  // 16-column layout, in the exact order of the owner's spreadsheet, THEN two appended reconciliation
  // columns (the spreadsheet's own order is preserved). Conv. exported as the raw ratio (as the file
  // stores it); money columns flagged so Excel/PDF format + subtotal correctly.
  // WHY the two extra columns (2026-07-30): "Acc. Sales" here is the PURE accessory$ — the same number
  // the Sales Report shows and the same one this POS report has always meant. The Accessory Targets
  // page measures achieved/target on accessory$ + the device SET-UP FEE (owner directive 2026-07-17:
  // the set-up fee is a separate PAY item, never folded into accessory$, but it DOES count toward the
  // accessory TARGET). Both come from the one shared classifier; showing the bridge (Set-up Fee) and
  // the target basis (Acc.+Set-up) is what lets the two pages be reconciled to the cent.
  // Headers route through colLabel (owner 2026-09-02): the second argument is the built-in default,
  // so with no carrier preset / tenant override every header renders exactly as before. On the Boost
  // side the mig-945 preset relabels 'edge' → 'ACIMA' (the Boost device-financing program) — same
  // field key, same numbers, carrier-appropriate terminology. Exports share these ExportColumns, so
  // the grid and the Excel/PDF sheets can never disagree on a header.
  const cols = (lk: string): ExportColumn[] => [
    { header: lk === 'store' ? 'Store' : 'Employee', field: lk, role: lk === 'store' ? 'store' : 'rep', get: (r) => r[lk] },
    // ★ TOTAL BOXES (owner ask 2026-12-15, §COMMCALC-126) ★ — the device units sold, from the same
    // shared cell pass every other box figure on the platform is rolled up from, gated on THIS
    // company's own declaration. A company that has declared no box vocabulary reads an em-dash and
    // the banner above says so: a 0 there would read as "this store sold no phones".
    { header: colLabel('boxes', 'Total Boxes'), field: 'boxes', type: 'number',
      get: (r) => boxValue(boxVocab, r.boxes) },
    { header: colLabel('total_activation', 'Total Activation'), field: 'total_activation', type: 'number', get: (r) => r.total_activation },
    { header: colLabel('activation', 'Activation'), field: 'activation', type: 'number', get: (r) => r.activation },
    { header: colLabel('port', 'Port'), field: 'port', type: 'number', get: (r) => r.port },
    { header: colLabel('byod', 'BYOD'), field: 'byod', type: 'number', get: (r) => r.byod },
    { header: colLabel('tablet', 'Tablet'), field: 'tablet', type: 'number', get: (r) => r.tablet },
    // the WATCH / connected-device category (index §6n) — 0 for every org with no device words configured
    { header: colLabel('watch', 'Watch'), field: 'watch', type: 'number', get: (r) => r.watch ?? 0 },
    { header: colLabel('home_internet', 'Home Internet'), field: 'home_internet', type: 'number', get: (r) => r.home_internet },
    { header: colLabel('edge', 'Edge'), field: 'edge', type: 'number', get: (r) => r.edge },
    { header: colLabel('upgrade', 'Upgrade'), field: 'upgrade', type: 'number', get: (r) => r.upgrade },
    { header: colLabel('total_phones', 'Total Phones'), field: 'total_phones', type: 'number', get: (r) => r.total_phones },
    { header: colLabel('trending_box', 'Trending Box'), field: 'trending_box', type: 'number', get: (r) => r.trending_box },
    { header: colLabel('bill_payment_qty', 'Bill Payment Qty'), field: 'bill_payment_qty', type: 'number', get: (r) => r.bill_payment_qty },
    { header: colLabel('amount', '$'), field: 'amount', money: true, get: (r) => r.amount },
    { header: colLabel('conv', 'Conv.'), field: 'conv', type: 'number', get: (r) => r.conv },
    { header: colLabel('acc_sales', 'Acc. Sales'), field: 'acc_sales', money: true, get: (r) => r.acc_sales },
    { header: colLabel('apb', 'APB'), field: 'apb', type: 'number', get: (r) => r.apb },
    { header: colLabel('trending_acc_sales', 'Trending Acc. Sales'), field: 'trending_acc_sales', money: true, get: (r) => r.trending_acc_sales },
    { header: colLabel('activation_fee', 'Activation Fee'), field: 'activation_fee', money: true, get: (r) => r.activation_fee },
    { header: colLabel('total_protect', 'Total Protect'), field: 'total_protect', type: 'number', get: (r) => r.total_protect },
    { header: colLabel('setup_fee', 'Set-up Fee'), field: 'setup_fee', money: true, get: (r) => r.setup_fee },
    // SET-UP FEE ECONOMICS (owner 2026-08-01, mig 263). Both are null until the tenant states the
    // percentage — rendered as an em-dash, never as a $0.00 that looks like a real answer.
    { header: colLabel('setup_fee_dealer_share', 'Dealer share'), field: 'setup_fee_dealer_share', money: true, get: (r) => r.setup_fee_dealer_share },
    { header: colLabel('setup_fee_employee_pay', 'Employee pay'), field: 'setup_fee_employee_pay', money: true, get: (r) => r.setup_fee_employee_pay },
    { header: colLabel('acc_plus_setup', 'Acc.+Set-up (target basis)'), field: 'acc_plus_setup', money: true, get: (r) => r.acc_plus_setup },
    // ★ HOW FAR THIS ROW IS FROM ITS OWN TARGET (owner ask 2026-12-15, §COMMCALC-126) ★
    // A store's goal is its own; a PERSON's is their share of their store's goal, apportioned by the
    // share of its published scheduled hours they hold (§COMMCALC-89/92) — never the store's figure
    // pinned onto everybody, which is what makes a 30-hour and a 100-hour rep read identically.
    // Both come from the targets endpoint; this page joins, derives and subtracts nothing.
    // A NULL IS A NULL: no goal, or nobody the schedule could measure, prints an em-dash — a 0
    // would read as "on target" for a person nobody has set a target for.
    { header: colLabel('target_activations', 'Activation Target'), field: 'target_activations', type: 'number',
      get: (r) => tgtCell(lk, r[lk], 'activations')?.goal ?? null },
    { header: colLabel('to_go_activations', 'Activations To Go'), field: 'to_go_activations', type: 'number',
      get: (r) => tgtCell(lk, r[lk], 'activations')?.need ?? null },
    { header: colLabel('target_accessories', 'Accessory Target'), field: 'target_accessories', money: true,
      get: (r) => tgtCell(lk, r[lk], 'accessories')?.goal ?? null },
    { header: colLabel('to_go_accessories', 'Accessory $ To Go'), field: 'to_go_accessories', money: true,
      get: (r) => tgtCell(lk, r[lk], 'accessories')?.need ?? null },
  ]
  // CLICK-A-HEADER SORT (owner 2026-08-10) — the same shared primitive <ReportShell> reports use, so a
  // hand-rolled table behaves identically. Column keys come from `cols(...)` (the export definition), so
  // the sortable columns and the exported columns can never drift apart. The TOTAL row is rendered
  // separately below and is therefore never sorted into the middle of the table.
  // Export BOTH tabs (like the file's two sheets), each with its own totals row appended.
  const withTotal = (rs: any[], tot: any, lk: string) => [...rs, { ...tot, [lk]: 'TOTAL' }]
  const exportSheets = [
    { name: 'By location', columns: cols('store'), rows: withTotal(data?.by_location?.rows || [], data?.by_location?.total || {}, 'store') },
    { name: 'By employee', columns: cols('employee'), rows: withTotal(data?.by_employee?.rows || [], data?.by_employee?.total || {}, 'employee') },
  ]

  // Tooltips only on the appended reconciliation columns (the POS report's 15 are unchanged). Keyed by
  // FIELD (not header text) so a relabeled column (mig 945 carrier presets / tenant overrides)
  // keeps its tooltip.
  const HEADER_TIPS: Record<string, string> = {
    boxes: 'Device units sold — the same box count the Sales Report, peer comparison and the targets '
      + 'box metric use, counted against the departments or categories THIS company has declared as its '
      + 'boxes. “—” means this company has declared no box vocabulary yet, so nothing can be identified.',
    target_activations: 'On the store tab, the store’s own monthly activation goal. On the employee tab, '
      + 'that person’s share of their store’s goal, apportioned by the share of its published scheduled '
      + 'hours they hold. “—” means no goal is saved, or the schedule holds no hours for that person.',
    to_go_activations: 'Goal less what has been achieved MONTH-TO-DATE — it does not narrow with a day '
      + 'range, because a target is a month’s figure. 0 means the goal is met; “—” means there is no goal '
      + 'to go towards. The TOTAL row sums what these stores still owe (a store already over target adds 0).',
    target_accessories: 'The accessory goal, on the same basis as the activation target beside it.',
    to_go_accessories: 'Accessory goal less the month-to-date achievement, on the accessory basis the '
      + 'Accessory Targets page measures (accessory $ + device set-up fee).',
    acc_sales: 'Accessory sales revenue ONLY — the device set-up fee is excluded (it is a separate pay item). Same number as the Sales Report.',
    setup_fee: 'Device set-up fee sold. A separate pay item, so it is NOT in Acc. Sales — but it DOES count toward the accessory target.',
    acc_plus_setup: 'Accessory sales + device set-up fee = the basis the Accessory Targets page measures achieved vs target on. THIS is the number to compare with that page.',
    setup_fee_dealer_share: 'What the CARRIER pays the dealer of the set-up / activation fee collected'
      + (activeCarrier === 'total' ? ' (e.g. 50%)' : ' (e.g. 100%)')
      + '. Informational — no employee payout reads it. “—” means nobody has entered the percentage yet.',
    setup_fee_employee_pay: 'The employee’s share of the set-up / activation fee collected, at the percentage configured for this tenant. “—” means the fee is not part of employee commission here, or no percentage has been entered.',
  }

  // A percentage nobody has entered is NOT zero dollars. Render it as an em-dash so the column
  // cannot be read as "the dealer gets nothing".
  const dash = (v: any) => (v === null || v === undefined ? '—' : fmt(v))
  // Grid columns = the export columns, plus a DISPLAY-ONLY `render` per column that reproduces the exact
  // POS-report formatting (int / $ / % / 2-dp / em-dash) and the reconciliation-column tooltips. <DataGrid>
  // handles the sticky header, the pinned Store/Employee column, click-sort and resize; the numbers still
  // come from each column's own `get`, so this stays byte-identical to what the report always showed.
  // One link per figure the server actually served a panel for, in the grid's own column order so a
  // reader finds the figure they are looking at. `cols(labelKey)` is the export definition, which is
  // what the grid renders, so the links and the columns cannot drift apart.
  const drillLinks = cols(labelKey)
    .map(c => c.field || '')
    .filter(f => f && f !== labelKey)
    .flatMap(f => drill.dl(`${drillTab}.${f}`,
      String(cols(labelKey).find(c => c.field === f)?.header || f)))

  const gridCols: ExportColumn[] = useMemo(() => cols(labelKey).map((c) => {
    const f = c.field || ''
    const render = (r: any) => {
      if (f === labelKey) return r[labelKey] || '—'
      if (f === 'conv') return pct(r.conv)
      if (f === 'apb') return n2(r.apb)
      if (f === 'setup_fee_dealer_share' || f === 'setup_fee_employee_pay') return dash(r[f])
      if (c.money) return fmt(r[f])
      return int(r[f])
    }
    return { ...c, render, tip: HEADER_TIPS[f] }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }), [labelKey, activeCarrier, colLabel])

  return (
    <div>
      <PageIntro
        title={<>📈 Executive MTD — {period}</>}
        right={<Link href="/commcalc/exec" style={{ fontSize: 12 }}>← Owner Overview</Link>}
        help={<>
          Month-to-date location &amp; employee sales — activations by type, phones, bill payments, accessory
          sales, and trending projections.{' '}
          {tr.factor
            ? (tr.basis === 'range'
              ? `Trending = selected days × ${tr.days_in_month} ÷ ${tr.elapsed_days} complete day${tr.elapsed_days === 1 ? '' : 's'} in the range.`
              : `Trending = MTD × ${tr.days_in_month} ÷ ${tr.elapsed_days} complete days.`)
            : ''}
        </>}
      />

      {/* DATA-FRESHNESS banner (owner 2026-08-27). A stalled feed is why report numbers "freeze" on a date —
          the report reads live, so if a feed stops ingesting, the numbers stop moving. Show which feed is
          stale, when it last ingested and the latest transaction date it carries, and link to fix it. Only
          renders when something is actually stale. */}
      {(fresh?.any_stale || fresh?.unrouted?.length > 0) && (
        <div style={{ background: 'var(--c-bg-fffbeb)', border: '1px solid var(--c-bg-fde68a)', color: 'var(--c-fg-92400e)', borderRadius: 8,
          padding: '10px 12px', fontSize: 12.5, marginBottom: 12 }}>
          <div style={{ fontWeight: 700, marginBottom: 4 }}>⚠️ Some data hasn’t updated — numbers below may be stale</div>
          {(fresh.feeds || []).filter((f: any) => f.stale && f.rows).map((f: any) => (
            <div key={f.key} style={{ marginTop: 2 }}>
              <b>{f.label}</b>: latest data {f.latest_data_date || '—'}
              {typeof f.days_stale === 'number' ? ` (${f.days_stale} day${f.days_stale === 1 ? '' : 's'} behind)` : ''}
              {f.last_ingest_at ? ` · last ingested ${String(f.last_ingest_at).slice(0, 10)}` : ''}
              {f.source === 'raw_custom_import' && f.recent_files?.length ? ` · last file: ${f.recent_files[0]}` : ''}
            </div>
          ))}
          {/* UNROUTED REPORTS — attachments that arrived but matched no import rule (a report renamed at the
              source). The precise cause: the email HAS the data, but no rule imported it. */}
          {fresh?.unrouted?.length > 0 && (
            <div style={{ marginTop: 8, paddingTop: 8, borderTop: '1px solid var(--c-bg-fde68a)' }}>
              <div style={{ fontWeight: 700 }}>📎 {fresh.unrouted.length} report{fresh.unrouted.length === 1 ? '' : 's'} arrived that no import rule matched:</div>
              <ul style={{ margin: '4px 0 0 18px', padding: 0 }}>
                {fresh.unrouted.slice(0, 6).map((n: string, i: number) => <li key={i}>{n}</li>)}
              </ul>
              <div style={{ marginTop: 4 }}>
                The email has the data, but no filename rule matched it. Open <Link href="/commcalc/email-imports" style={{ color: 'var(--c-fg-92400e)', textDecoration: 'underline' }}>Data Imports → Email Imports</Link> and
                add or widen a rule so the name matches (e.g. <code>*Sales*Transaction*Details*</code> → daily sales), then <b>Run now</b>.
              </div>
            </div>
          )}
          <div style={{ marginTop: 6 }}>
            New files aren’t being ingested. Open <Link href="/commcalc/email-imports" style={{ color: 'var(--c-fg-92400e)', textDecoration: 'underline' }}>Data Imports → Email Imports</Link>,
            check the processed history, and click <b>Run now</b>. If the latest file isn’t in the inbox, the report email stopped arriving for those days.
          </div>
        </div>
      )}

      {/* NARRATIVE BANNER — plain-English "how this month is going vs last" above the grid. Deterministic
          (computed from the same numbers below), so it can never disagree with the table. */}
      <NarrativeBanner url={narrativeUrl} />

      {/* RULE FIVE standardized filter bar — market -> store cascade (checkbox dropdowns) + employees,
          pick-don't-type over the org's real data, applied SERVER-SIDE so the tables, the trending math
          AND the exports all reflect the same selection. Period comes from the global header selector. */}
      <StandardFilterBar
        value={filt} onChange={setFilt} periodMode="range"
        show={{ period: true, stores: true, markets: true, reps: true }}
        cascadeStores={cascadeStores}
        repOptions={repOpts}
        storeLabel="Stores…" marketLabel="Markets…" repLabel="Employees…"
      />

      {/* DATE-RANGE STATUS (owner 2026-08-11). The window is scoped to the month in the header — the
          report is built from that one month's sales union — so when the server clamps it, says the
          window misses the month entirely, or drops undated lines, the page states it rather than
          showing a narrowed number that looks like the whole story. */}
      {dr.active && (
        <div style={{ fontSize: 12, marginBottom: 10 }}>
          <span style={{ background: dr.no_overlap ? 'var(--c-bg-fef3f2)' : 'var(--surface2)',
            color: dr.no_overlap ? 'var(--c-fg-b42318)' : 'var(--text2)', borderRadius: 8, padding: '4px 10px' }}>
            {dr.no_overlap ? (
              <>The selected dates fall outside <b>{period}</b> ({dr.month_from} → {dr.month_to}) — nothing to
                show. Pick dates inside the month, or change the month in the header.</>
            ) : (
              <>Showing <b>{dr.from}</b> → <b>{dr.to}</b>
                {dr.clamped && <> · clamped to <b>{period}</b> (you asked for {dr.requested_from || dr.month_from} → {dr.requested_to || dr.month_to}; this report is built from one month at a time)</>}
                {dr.undated_excluded > 0 && <> · {dr.undated_excluded} line{dr.undated_excluded === 1 ? '' : 's'} with no date excluded (they cannot be placed in a range)</>}
                {' '}· tables, totals and exports all follow the range.</>
            )}
          </span>
        </div>
      )}

      {/* ★ WHAT THE BOX COLUMN RESTS ON (§COMMCALC-126) ★ — a company that has declared no box
          vocabulary identifies no boxes, and the column is an em-dash rather than a 0 (owner
          directive 2026-10-30: zero is a plausible-looking wrong answer). The banner names where the
          declaration is made, because a warning that cannot be acted on is noise (§COMMCALC-99). */}
      {!boxesAreDeclared(boxVocab) && (
        <div className="card" style={{ padding: 12, marginBottom: 10, borderLeft: '3px solid var(--amber)', fontSize: 13 }}>
          <b>Total Boxes cannot be measured for this company yet.</b> Nothing has been declared as a box,
          so no sale line can be identified as one — the column shows “—” rather than 0, because this
          company may well have sold phones. Declare which {boxVocab?.field === 'department' || !boxVocab?.field ? 'POS departments' : `${boxVocab.field} values`}
          {' '}count as a box under <ScreenLink to="sales_report_settings" />.
        </div>
      )}
      {/* ★ A DECLARATION THAT EXISTS AND FITS NOTHING (§COMMCALC-115) ★ — presence of a mapping is
          not evidence it works, and this is the shape in which that defect hid for months: a
          confident zero on a month that plainly had sales. The measured fit is on the mapping screen. */}
      {boxDeclarationFitsNothing(boxVocab, total?.boxes, src.feed_rows ?? src.raw_rows) && (
        <div className="card" style={{ padding: 12, marginBottom: 10, borderLeft: '3px solid var(--amber)', fontSize: 13 }}>
          <b>No sale line was identified as a box this month</b>, although this month has sales. The
          {' '}{boxVocab?.field || 'department'} values declared as boxes
          {boxVocab?.values?.length ? ` (${boxVocab.values.join(', ')})` : ''} may not be how this
          company&rsquo;s feed names its devices — check what the mapping actually matches under
          {' '}<ScreenLink to="sales_report_settings" />.
        </div>
      )}

      {boxVocab && boxVocab.refused && (
        <div className="card" style={{ padding: 12, marginBottom: 10, borderLeft: '3px solid var(--amber)', fontSize: 13 }}>
          <b>The box mapping for this company was refused</b>, so boxes are being counted the default way
          (the POS department matched exactly): {boxVocab.refused}
        </div>
      )}

      {/* THE TARGET COLUMNS COULD NOT BE READ. Said plainly, because empty target cells and "nothing
          left to do" look identical in a table. */}
      {tgt?.degraded && (
        <div className="card" style={{ padding: 12, marginBottom: 10, borderLeft: '3px solid var(--amber)', fontSize: 13 }}>
          <b>Targets unavailable.</b> {tgt.degraded_reason}
        </div>
      )}

      {/* Source-coverage transparency (owner's debug-first mandate): which source led the union and how
          many stores it surfaced — so a partial-feed month that hid stores is self-evident here. */}
      {(src.stores_shown != null) && (
        <div style={{ fontSize: 12, color: 'var(--text2)', marginBottom: 10 }}>
          <span style={{ background: 'var(--surface2)', borderRadius: 8, padding: '4px 10px' }}>
            Reading <b>{sourceLabel(src.primary === 'daily_sales_feed' ? 'daily_sales_feed' : 'raw_sales')}</b>
            {' '}· <b>{src.stores_shown}</b> store{src.stores_shown === 1 ? '' : 's'} shown
            {' '}(feed {src.feed_rows ?? 0} · monthly upload {src.raw_rows ?? 0} rows)
            {src.stores_from_other > 0 && <> · <b>{src.stores_from_other}</b> store{src.stores_from_other === 1 ? '' : 's'} pulled from {src.other === 'raw_sales' ? `the ${sourceLabel('raw_sales')}` : 'the feed'} that the primary didn’t carry</>}
            {src.filled_cells > 0 && <> · {src.filled_cells} filled + {src.richer_cells || 0} richer store-day cell(s)</>}
          </span>
        </div>
      )}

      {/* ACTIVATION-CLASSIFICATION GAP (owner 2026-08-13, "luxelink activations don't match [the POS]").
          Total Activation = distinct transactions whose Contract Type resolves to an activation bucket
          (Activation/Port/BYOD/Upgrade). A Contract Type the tenant's map doesn't cover — a Total-carrier
          tenant's Home Internet / FiOS / Tablet activation labels are the usual culprits — resolves to None
          and is EXCLUDED, so this total reads lower than the POS MTD count that includes them. Naming the
          uncounted labels (and how many transactions each hides) turns a silent low number into a one-click
          fix in Classification settings. Hidden when nothing is unmapped (note null).
          TERMINOLOGY GATE (owner 2026-09-02, mig 945): the paragraph names the POS MTD reconciliation,
          which is meaningless terminology where the carrier preset turns it off (Boost preset: off; Total
          preset / no preset: on — today's behavior, byte-identical). bannerOn is CONFIG resolution (tenant
          override > carrier preset > default on) — never a carrier branch in code. */}
      {gaps.note && bannerOn('unrecognized_ct_recon') && (
        <div style={{ fontSize: 12.5, marginBottom: 10, background: 'var(--c-bg-fffbeb)', border: '1px solid var(--c-bg-fde68a)',
          color: 'var(--c-fg-92400e)', borderRadius: 8, padding: '9px 12px' }}>
          <div style={{ fontWeight: 700, marginBottom: 3 }}>⚠️ Some activations aren’t being counted in Total Activation</div>
          <div style={{ marginBottom: unrecCts.length ? 6 : 0 }}>
            Home Internet, FiOS, FWA and Tablet activations are now counted automatically. These remaining
            Contract Type labels still aren’t recognized, so their transactions fall out of the activation
            count (this is why the total can read lower than the {pos} MTD report, which counts them).
          </div>
          {unrecCts.length > 0 && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 6 }}>
              {unrecCts.slice(0, 12).map((u) => (
                <span key={u.contract_type} style={{ background: 'var(--c-bg-fef3c7)', border: '1px solid var(--c-bg-fcd34d)',
                  borderRadius: 6, padding: '2px 8px', whiteSpace: 'nowrap' }}>
                  {u.contract_type} <b>×{u.transactions}</b>
                </span>
              ))}
              {unrecCts.length > 12 && <span style={{ padding: '2px 4px' }}>+{unrecCts.length - 12} more…</span>}
            </div>
          )}
          <div>
            Map each label to <b>Activation</b>, <b>BYOD</b> or <b>Upgrade</b> (or <b>None</b> to exclude on
            purpose) in{' '}
            <Link href="/commcalc/sales-report" style={{ color: 'var(--c-fg-92400e)', fontWeight: 700, textDecoration: 'underline' }}>
              Sales Report → ⚙ Classification settings
            </Link>{' '}
            and this total will reconcile to {pos}. This changes reporting only — no commission pay is affected.
          </div>
        </div>
      )}

      {/* ROWS EXIST BUT NOTHING TO COUNT / NO ROWS — name the upload that feeds this page, with the link
          (the Vzone July 2026 case: 238 rows, department / category / product name blank on every one,
          because the file that landed was the by-product aggregate, not the line-level export). */}
      {landingEmpty && landing && (
        <div style={{ fontSize: 12.5, marginBottom: 10, background: 'var(--c-bg-fffbeb)', border: '1px solid var(--c-bg-fcd34d)',
          color: 'var(--c-fg-92400e)', borderRadius: 8, padding: '9px 12px' }}>
          <div style={{ fontWeight: 700, marginBottom: 3 }}>
            {landing.rows === 0 ? 'No sales lines for this period yet' : `${landing.rows.toLocaleString()} sales lines for this period carry none of the columns this page counts`}
          </div>
          <div style={{ marginBottom: 6 }}>
            {landing.rows === 0
              ? <>Nothing has landed in {landing.tables.map((t, i) => <span key={t}>{i ? ' / ' : ''}<code>{t}</code></span>)} for this period.</>
              : <>Every row is blank on <b>{(landing.blank_fields || []).join(' / ')}</b> — the file that fed this period did not carry them (a product-level or summary export instead of the line-level one), so there is nothing to classify.</>}
            {' '}This page reads the <b>line-level</b> sales export. Upload it as:
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
            {(landing.feeds || []).map(f => (
              <span key={f.key} style={{ background: 'var(--c-bg-fef3c7)', border: '1px solid var(--c-bg-fcd34d)', borderRadius: 6, padding: '2px 8px' }}>
                <b>{f.label}</b>{' — under '}
                {f.where?.screen && f.where.screen in SCREENS ? <ScreenLink to={f.where.screen as ScreenKey}>{f.where.label}</ScreenLink> : f.where?.label}
                {f.where?.upload_types?.length ? <> (the &apos;{f.where.upload_types[0]}&apos; tile)</> : null}
              </span>
            ))}
            {!(landing.feeds || []).length && <span>no report kind feeds these tables for your declared POS / carrier — define one under <ScreenLink to="onboarding_intake" /></span>}
          </div>
        </div>
      )}

      {/* NO LINE COULD BE TOLD APART AS AN ACTIVATION (owner 2026-09-21: "88 txns but not a break up in to
          activations and upgrade etc, also nothing on exec mtd"). The rows are here and carry the columns; the
          activation TYPE lives in a column the org's rules do not read yet (a category path, a product name).
          The way back is the intake step that maps the words — a ScreenLink, never a second link map. */}
      {/* THE TWIN (2026-09-21): a saved word inside nearly every line makes every invoice an activation — the
          predicate's count carries `refused`; the split shown below is NOT a split until the word is fixed. */}
      {!landingEmpty && landing?.classified?.rules_refused && (
        <div style={{ fontSize: 12.5, marginBottom: 10, background: 'var(--c-bg-fef2f2)', border: '1px solid var(--c-bg-fca5a5)',
          color: 'var(--c-fg-991b1b)', borderRadius: 8, padding: '9px 12px' }}>
          <div style={{ fontWeight: 700, marginBottom: 3 }}>
            The activation rule in force cannot be trusted — the activation columns below count nearly every invoice
          </div>
          <div>
            {landing.classified.note} ({(landing.classified.refused || []).map(b => `"${b.token}" under ${b.class.replace(/_/g, ' ')}: ${Math.round(b.ratio * 100)}% of lines`).join('; ')}).
            Fix the words under <ScreenLink to="onboarding_intake">Onboarding — Commission Intake</ScreenLink> (step {landing.classified.map_at?.step || '2.5a'}).
          </div>
        </div>
      )}
      {!landingEmpty && landing?.classified?.gate_open && (
        <div style={{ fontSize: 12.5, marginBottom: 10, background: 'var(--c-bg-fffbeb)', border: '1px solid var(--c-bg-fcd34d)',
          color: 'var(--c-fg-92400e)', borderRadius: 8, padding: '9px 12px' }}>
          <div style={{ fontWeight: 700, marginBottom: 3 }}>
            {landing.classified.scanned.toLocaleString()} sales lines this period, and no line could be told apart as an activation or upgrade
          </div>
          <div>
            The activation columns read 0 because the rules in force read only <b>{(landing.classified.fields || []).join(' / ')}</b> and no line carries an activation word there
            (rule source: {landing.classified.source}). Map which words mean activation / upgrade / bring-your-own-device / port-in under{' '}
            <ScreenLink to="onboarding_intake">Onboarding — Commission Intake</ScreenLink> (step {landing.classified.map_at?.step || '2.5a'}, &quot;What counts as an activation&quot;) — the rows are already landed, nothing needs re-uploading.
          </div>
        </div>
      )}

      {/* METRIC-DEFINITION COVERAGE (mig 962). A column reading 0 because its definition describes some
          other tenant's POS vocabulary is indistinguishable from a genuine 0 — that is the whole defect.
          This says which bucket matched nothing and what the data actually contains. No carrier or
          tenant name appears here: the values shown are read from the tenant's own rows (RULE TWO). */}
      {covGaps.length > 0 && !landingEmpty && (
        <div style={{ fontSize: 12.5, marginBottom: 10, background: 'var(--c-bg-fef2f2)', border: '1px solid var(--c-bg-fecaca)',
          color: 'var(--c-fg-991b1b)', borderRadius: 8, padding: '9px 12px' }}>
          <div style={{ fontWeight: 700, marginBottom: 3 }}>
            ⚠️ {covGaps.length === 1 ? 'A metric definition matches' : `${covGaps.length} metric definitions match`} none of this period’s sales lines
          </div>
          <div style={{ marginBottom: 6 }}>
            These columns are showing <b>0</b> because their stored department/category tokens don’t appear
            in this tenant’s data — not because there were no sales. Each one below says what can be done
            about it, measured from this tenant’s own values. Reporting only — no commission pay is affected.
          </div>
          {covGaps.slice(0, 4).map((g) => (
            <MetricGapFix key={g.bucket} gap={g} onFixed={load} onOpenPanel={() => setShowCfg(true)} />
          ))}
          {covGaps.length > 4 && (
            <div style={{ marginTop: 4 }}>
              …and {covGaps.length - 4} more. Open <b>⚙ Metric definitions</b> below for the rest.
            </div>
          )}
        </div>
      )}

      {/* SOURCE OF TRUTH (mig 923). When the tenant names Activation Details the activation basis, Total
          Activation on this page comes from that report (distinct Serial#) and EXCLUDES Upgrade — the
          POS-consistent definition that matches /activation-counts. Says so plainly so the number is never
          silently redefined. Hidden on the default sales basis (active:false). */}
      {data?.activation_source?.active && (
        <div style={{ fontSize: 12.5, marginBottom: 10, background: 'var(--c-bg-ecfdf5)', border: '1px solid var(--c-bg-6ee7b7)',
          color: 'var(--c-fg-065f46)', borderRadius: 8, padding: '9px 12px' }}>
          <span style={{ fontWeight: 700 }}>✓ Activations from the Activation Details report (basis of truth).</span>{' '}
          Total Activation counts distinct devices and <b>excludes Upgrade</b> ({pos}-consistent); Upgrade is shown
          in its own column. {int(data.activation_source.ad_rows || 0)} activation rows for this window.{' '}
          <Link href="/commcalc/activations" style={{ color: 'var(--c-fg-065f46)', fontWeight: 700, textDecoration: 'underline' }}>
            Open the Activations report &amp; reconciliation →
          </Link>
        </div>
      )}

      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap', marginBottom: 8 }}>
        <div style={{ display: 'inline-flex', border: '1px solid var(--border)', borderRadius: 8, overflow: 'hidden' }}>
          {(['location', 'employee'] as const).map((tb) => (
            <button key={tb} onClick={() => setTab(tb)}
              style={{ padding: '6px 14px', fontSize: 13, fontWeight: 600, border: 'none', cursor: 'pointer',
                background: tab === tb ? 'var(--accent)' : 'transparent', color: tab === tb ? 'var(--c-fg-ffffff)' : 'var(--text2)' }}>
              {tb === 'location' ? 'By location' : 'By employee'}
            </button>
          ))}
        </div>
        <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
          <button onClick={() => setShowCfg((s) => !s)} style={{ fontSize: 12, background: 'none', border: '1px solid var(--border)', borderRadius: 6, padding: '5px 10px', cursor: 'pointer', color: 'var(--text2)' }}>
            ⚙︎ Metric definitions
          </button>
          {/* "A place to fix the column labels as per the carrier" (owner 2026-09-02) — the carrier
              preset applies automatically; this panel is where a tenant overrides any label. */}
          <button onClick={() => setShowLabels((s) => !s)} style={{ fontSize: 12, background: 'none', border: '1px solid var(--border)', borderRadius: 6, padding: '5px 10px', cursor: 'pointer', color: 'var(--text2)' }}>
            🏷️ Column labels
          </button>
          {/* THE FILE SAYS WHICH FILTERS PRODUCED IT (index §CORE-85). This is the report the defect
              was reported on: two December 2026 exports a minute apart read 466 activations over 16
              stores and 4 over one, and both were correct — the first was filtered to markets
              NYC + NJ + LI, the second to one store AND one rep. `filt` is the SAME value this
              page sends to the server as `stores` / `markets` / `reps`, so the footer can never
              name a different narrowing from the one the numbers were computed under. */}
          <ReportExportBar title={`Executive MTD ${period}`} filename={`exec_mtd_${String(period).replace(/\s+/g, '_')}`} sheets={exportSheets} filters={filt} />
        </div>
      </div>

      {showCfg && <MetricConfigPanel onClose={() => setShowCfg(false)} onSaved={load} />}
      {showLabels && <ReportLabelSettings onClose={() => setShowLabels(false)} onSaved={reloadLabels} />}

      {loading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}><div className="spinner" /></div>
      ) : err ? (
        <div className="card" style={{ padding: 16, borderLeft: '3px solid var(--c-bg-b42318)', color: 'var(--c-fg-b42318)', fontSize: 13 }}>Could not load MTD summary: {err}</div>
      ) : rows.length === 0 ? (
        <div className="card" style={{ textAlign: 'center', padding: 50, color: 'var(--text3)' }}>
          {hasFilter
            ? <>No sales match the selected filter for {period}. <span style={{ color: 'var(--accent)', cursor: 'pointer' }} onClick={clearFilters}>Clear filters</span>.</>
            : <>No sales for {period}. (If the daily feed is ingesting but this is empty, run the sales promotion —
              POST /commcalc/sales/promote-due — or check the tenant&apos;s sales mailbox.)</>}
        </div>
      ) : (
        <div className="card" style={{ padding: 0 }}>
          {/* High-density grid: the Store/Employee column stays pinned while the 20+ metric columns scroll
              sideways, the header ribbon stays put on vertical scroll, and every column click-sorts and
              drag-resizes. The TOTAL row is pinned to the footer. */}
          <DataGrid columns={gridCols} rows={rows} totalRow={total} maxHeight="72vh" storageKey="exec-mtd" />
        </div>
      )}

      {/* WHERE THE TOTAL ROW'S FIGURES CAME FROM. One link per figure, opening the rows of the tab
          on screen. Nothing is shown when the server served no panel — a month whose tables are
          empty offers no link rather than a link to an empty panel. */}
      {!loading && !err && drillLinks.length > 0 && (
        <div className="card" style={{ padding: '10px 12px', marginTop: 12 }}>
          <div style={{ fontSize: 12, color: 'var(--text2)', marginBottom: 6 }}>
            Where the <b>TOTAL</b> row&apos;s figures came from — open any one to see the{' '}
            {tab === 'location' ? 'stores' : 'employees'} it was added up from and which data each
            was read out of.
          </div>
          <DrillTileLinks drills={drillLinks} open={drill.open} onToggle={drill.toggle} />
        </div>
      )}
      {drill.panel && <div style={{ marginTop: 12 }}>
        <DrillDownPanel panel={drill.panel} extraColumns={DRILL_COLUMNS} />
      </div>}

      {!loading && !err && rows.length > 0 && (
        <p style={{ fontSize: 12, color: 'var(--text3)', marginTop: 12, maxWidth: 900 }}>
          <b>Two accessory numbers, on purpose.</b> <b>Acc. Sales</b> is accessory sales revenue only —
          the device <b>set-up fee</b> is a separate pay item and is never folded into it (owner
          directive 2026‑07‑17), which is why it has its own column. The{' '}
          <a href="/commcalc/targets/accessories">Accessory Targets</a> page measures achieved‑vs‑target
          on <b>Acc.+Set‑up</b> — so compare that column, not Acc. Sales, when the two pages look
          different. Both bases come from the SAME shared classifier and the same sales rows as the
          Sales Report; <b>APB</b> and <b>Trending Acc. Sales</b> stay on the pure Acc. Sales basis.
        </p>
      )}
    </div>
  )
}

// ── THE FIX, WHERE THE WARNING IS (§COMMCALC-99) ──────────────────────────────────────────────────
// Owner, 2026-12-04: *"show a way to fix them along with this message otherwise it does not mean
// anything, show the entire workflow and process to get these fixed"*. The old banner named ⚙ Metric
// definitions and stopped there, and that panel could express only ONE of the two answers a gap has —
// so for a tenant whose feed carries no such line AT ALL (measured: 57,153 lines, 23 months, not one
// bill-payment or activation-fee word), the only reachable answer was the one that cannot help.
//
// Both answers live here now, and the verdict which one applies is the SERVER's (`gap.fix.kind`), read
// from the tenant's own values — never guessed from the length of a list on this side.
//
// Both writes go through the ONE writer, `PUT /commcalc/exec-metric-config`. This component holds no
// vocabulary of its own: the words it offers are the server's candidates and the rules it sends are the
// server's proposal, so no tenant's spelling can be typed into this file (RULE TWO).
const GAP_FIELD_LABEL: Record<string, string> = { category: 'category', department: 'department', product_desc: 'product name' }

function MetricGapFix({ gap, onFixed, onOpenPanel }: { gap: MetricGap; onFixed: () => void; onOpenPanel: () => void }) {
  const [busy, setBusy] = useState<'apply' | 'absent' | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const fix = gap.fix
  const name = gap.bucket.replace(/_/g, ' ')
  const put = (body: Record<string, unknown>, which: 'apply' | 'absent') => {
    setBusy(which); setErr(null)
    api(`/api/v1/commcalc/exec-metric-config${orgParam() ? '?' + orgParam().slice(1) : ''}`,
      { method: 'PUT', body: JSON.stringify({ bucket: gap.bucket, ...body }) })
      .then((r: { ok?: boolean; error?: string; hint?: string } | null) => {
        if (r?.ok === false) throw new Error(r?.error || r?.hint || 'could not save')
        onFixed()
      })
      .catch((e) => setErr(String(e?.message || e)))
      .finally(() => setBusy(null))
  }
  const chip = (bg: string, bd: string): React.CSSProperties => ({
    background: `var(${bg})`, border: `1px solid var(${bd})`, borderRadius: 6,
    padding: '2px 8px', whiteSpace: 'nowrap',
  })
  const btn: React.CSSProperties = { fontSize: 12, fontWeight: 600, padding: '4px 10px', borderRadius: 6, cursor: 'pointer' }
  return (
    <div style={{ marginBottom: 8, paddingTop: 6, borderTop: '1px solid var(--c-bg-fecaca)' }}>
      <b>{name}</b>{' '}
      <span style={{ color: 'var(--c-fg-b91c1c)' }}>({gap.source === 'tenant' ? 'your saved definition'
        : gap.source === 'carrier_preset' ? 'inherited carrier preset' : 'built-in default'})</span>

      {/* (a) THE WORDS ARE WRONG — the words that WERE measured, each with the lines it would catch and
          the tenant's own values it was read out of, so nobody types a word from memory. */}
      {fix?.kind === 'tokens' && (
        <div style={{ marginTop: 4 }}>
          <div style={{ marginBottom: 4 }}>
            These words appear in this tenant’s own data and would catch the lines this column is missing:
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 5 }}>
            {fix.candidates.slice(0, 6).map((c) => (
              <span key={`${c.field}-${c.token}`} style={chip('--c-bg-ecfdf5', '--c-bg-6ee7b7')} title={(c.samples || []).join(' · ')}>
                {GAP_FIELD_LABEL[c.field] || c.field}: <b>{c.token}</b> ×{c.lines}
              </span>
            ))}
          </div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <button onClick={() => put({ rules: fix.proposal }, 'apply')} disabled={busy !== null}
              style={{ ...btn, background: 'var(--accent)', color: 'var(--c-fg-ffffff)', border: 'none' }}>
              {busy === 'apply' ? 'Saving…' : `Use these words${fix.preview ? ` — would count ${fix.preview.toLocaleString()} lines` : ''}`}
            </button>
            <button onClick={onOpenPanel} disabled={busy !== null}
              style={{ ...btn, background: 'none', border: '1px solid var(--c-bg-fca5a5)', color: 'var(--c-fg-991b1b)' }}>
              Edit the words by hand
            </button>
            <button onClick={() => put({ rules: fix.rules, applicable: false }, 'absent')} disabled={busy !== null}
              style={{ ...btn, background: 'none', border: '1px solid var(--c-bg-fca5a5)', color: 'var(--c-fg-991b1b)' }}>
              {busy === 'absent' ? 'Saving…' : `We have no ${name}`}
            </button>
          </div>
        </div>
      )}

      {/* (b) NO CANDIDATE WORD ANYWHERE — the honest two answers, and NEITHER is taken for the tenant.
          A silent code change that marked the bucket absent would be hiding a possibly-missing feed. */}
      {fix?.kind === 'declare_absent' && (
        <div style={{ marginTop: 4 }}>
          <div style={{ marginBottom: 5 }}>
            No {name} word appears anywhere in this tenant’s department, category or product names this
            period, so <b>no token can be right</b>. Either this tenant has no such line — the 0 is then
            correct and this warning should stop — or the file that carries it has not been uploaded.
          </div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <button onClick={() => put({ rules: fix.rules, applicable: false }, 'absent')} disabled={busy !== null}
              style={{ ...btn, background: 'var(--accent)', color: 'var(--c-fg-ffffff)', border: 'none' }}>
              {busy === 'absent' ? 'Saving…' : `We have no ${name} — stop warning me`}
            </button>
            <Link href="/commcalc/upload" style={{ ...btn, background: 'none', border: '1px solid var(--c-bg-fca5a5)',
              color: 'var(--c-fg-991b1b)', textDecoration: 'none' }}>
              A file is missing — go to uploads
            </Link>
            <button onClick={onOpenPanel} disabled={busy !== null}
              style={{ ...btn, background: 'none', border: '1px solid var(--c-bg-fca5a5)', color: 'var(--c-fg-991b1b)' }}>
              Set the words by hand
            </button>
          </div>
        </div>
      )}

      {/* (c) the two readings of "matched" disagree. No button: a fix aimed at a question nobody asked. */}
      {fix?.kind === 'disagreement' && (
        <div style={{ marginTop: 4 }}>
          Two readings of this column disagree about what it matched, so no fix is offered here — this is
          a defect to report, not a setting to change.
        </div>
      )}

      {/* what the data actually contains, kept beneath the fix: the answer to "then what IS in there". */}
      {((gap.unmatched_departments || []).length > 0 || (gap.unmatched_categories || []).length > 0) && (
        <details style={{ marginTop: 5 }}>
          <summary style={{ cursor: 'pointer', color: 'var(--c-fg-b91c1c)' }}>What this period’s lines actually say</summary>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 4 }}>
            {(gap.unmatched_departments || []).slice(0, 5).map(([v, n]) => (
              <span key={`d-${v}`} style={chip('--c-bg-fee2e2', '--c-bg-fca5a5')}>dept: {v} <b>×{n}</b></span>
            ))}
            {(gap.unmatched_categories || []).slice(0, 5).map(([v, n]) => (
              <span key={`c-${v}`} style={chip('--c-bg-fee2e2', '--c-bg-fca5a5')}>cat: {v} <b>×{n}</b></span>
            ))}
          </div>
        </details>
      )}
      {err && <div style={{ marginTop: 4, fontWeight: 600 }}>Could not save: {err}</div>}
    </div>
  )
}

// ── Admin-editable metric definitions (SAP-configurable; no hard-coded classifier) ──────────────────
// The shape `GET /commcalc/exec-metric-config` serves. `source` and `applicable` arrived with
// §COMMCALC-99: the panel could not previously say where a definition came from, nor that a bucket was
// already declared not applicable.
type MetricCfgEntry = { rules: Record<string, string[]>; basis: string; source?: string; applicable?: boolean }
type MetricCfgState = { buckets: string[]; config: Record<string, MetricCfgEntry> }

function MetricConfigPanel({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const narrow = useNarrowViewport()   // §CORE-25 — a pinned pane stacks rather than starving its sibling on a phone
  const { pos } = usePosTerm()   // the tenant's POS name in copy (lib/report-labels.ts)
  const [cfg, setCfg] = useState<any>(null)
  const [saving, setSaving] = useState<string | null>(null)
  useEffect(() => { api('/api/v1/commcalc/exec-metric-config').then(setCfg).catch(console.error) }, [])
  // `activation` is deliberately absent (2026-09-21): the activation split — BYOD / Upgrade / Port and the
  // words that name them, in whichever column carries them — has ONE home now, set under Onboarding —
  // Commission Intake step 2.5a (accessory_config.activation_details_rules). A row here would be a second copy.
  const BUCKET_KEYS: Record<string, string[]> = {
    phones: ['category', 'category_contains', 'department_contains'],
    bill_payment: ['department', 'category', 'category_contains', 'department_contains', 'product_desc_contains'],
    accessory: ['category', 'category_contains', 'product_desc_contains'],
    activation_fee: ['product_desc_contains', 'category_contains'],
    protect: ['product_desc_contains', 'exclude_product_desc_contains', 'exclude_department', 'exclude_category'],
  }
  const setTok = (bucket: string, key: string, csv: string) => {
    setCfg((c: any) => {
      const nc = { ...c, config: { ...c.config, [bucket]: { ...c.config[bucket], rules: { ...c.config[bucket].rules, [key]: csv.split(',').map((s) => s.trim().toLowerCase()).filter(Boolean) } } } }
      return nc
    })
  }
  const save = (bucket: string, applicable?: boolean) => {
    setSaving(bucket)
    // ONE writer for both answers (§COMMCALC-99). `applicable` is sent only when this call is about it,
    // so saving words never silently re-declares a bucket the tenant had marked absent.
    const body: Record<string, unknown> = { bucket, rules: cfg.config[bucket].rules, basis: cfg.config[bucket].basis }
    if (applicable !== undefined) body.applicable = applicable
    api('/api/v1/commcalc/exec-metric-config', { method: 'PUT', body: JSON.stringify(body) })
      .then(() => {
        // keep the tick box in step with what was just written, without a second GET
        if (applicable !== undefined) {
          setCfg((c: MetricCfgState) => ({ ...c, config: { ...c.config, [bucket]: { ...c.config[bucket], applicable } } }))
        }
        onSaved()
      })
      .catch(console.error).finally(() => setSaving(null))
  }
  if (!cfg) return <div className="card" style={{ padding: 16, marginBottom: 12 }}>Loading definitions…</div>
  return (
    <div className="card" style={{ padding: 16, marginBottom: 12 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 8 }}>
        <div style={{ fontWeight: 700, fontSize: 14 }}>Metric definitions (config — comma-separated tokens, case-insensitive)</div>
        <button onClick={onClose} style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text3)' }}>✕</button>
      </div>
      <p style={{ fontSize: 12, color: 'var(--text3)', margin: '0 0 10px' }}>
        These map raw sales lines to the MTD buckets. Tokens match the stored <code>department</code> /
        <code>category</code> (a {pos} export stores either the Category or the System Category column) or
        a substring of <code>product_desc</code>. Editing here does NOT touch commission pay.
      </p>
      <p style={{ fontSize: 12, color: 'var(--text2)', margin: '0 0 10px', padding: '7px 9px', background: 'var(--surface2)', borderRadius: 6 }}>
        ℹ️ <b>Activation type</b> (Activation/BYOD/Upgrade counts) and <b>Accessory $</b> now flow from the
        shared Sales Report classifier + the Sales Report’s <b>Classification settings</b> — counted by
        <b> distinct transaction</b> — so Executive MTD, the Sales Report and Daily Targets always agree.
        The tokens below drive the per-line columns
        (<b>Total Phones / Bill Payment / Activation Fee / Total Protect</b>). The activation split
        (New / Port / BYOD / Upgrade — and which column carries those words) is set in ONE place:{' '}
        <ScreenLink to="onboarding_intake">Onboarding — Commission Intake</ScreenLink>, step 2.5a &quot;What counts as an activation&quot;.
        <code>category_contains</code> / <code>department_contains</code> match a substring of a category path.
      </p>
      {(cfg.buckets as string[]).filter((b) => b !== 'activation').map((b) => (
        <div key={b} style={{ borderTop: '1px solid var(--border)', padding: '8px 0' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div style={{ fontWeight: 600, fontSize: 13 }}>{b} <span style={{ color: 'var(--text3)', fontWeight: 400 }}>({cfg.config[b].basis})</span>
              {/* WHERE THIS DEFINITION CAME FROM (§COMMCALC-99): an inherited preset or a built-in default
                  must never read as a choice this tenant made — that is what made the silent 0 unexplainable. */}
              {cfg.config[b].source && <span style={{ color: 'var(--text3)', fontWeight: 400, marginLeft: 6 }}>
                · {cfg.config[b].source === 'tenant' ? 'your saved definition'
                  : cfg.config[b].source === 'carrier_preset' ? 'inherited carrier preset' : 'built-in default'}</span>}
              {cfg.config[b].applicable === false && <span style={{ color: 'var(--c-fg-b45309)', fontWeight: 600, marginLeft: 6 }}>· marked not applicable</span>}
            </div>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              {/* THE SECOND ANSWER, reachable at last. mig 963 added the column and nothing could write
                  it, so "this tenant has no such line" could only be said in SQL. */}
              <label style={{ fontSize: 12, color: 'var(--text2)', display: 'inline-flex', gap: 4, alignItems: 'center', cursor: 'pointer' }}>
                <input type="checkbox" checked={cfg.config[b].applicable === false} disabled={saving === b}
                  onChange={(e) => save(b, !e.target.checked)} />
                we have no {b.replace(/_/g, ' ')}
              </label>
              <button onClick={() => save(b)} disabled={saving === b} style={{ fontSize: 12, padding: '3px 10px', cursor: 'pointer' }}>{saving === b ? 'Saving…' : 'Save'}</button>
            </div>
          </div>
          {(BUCKET_KEYS[b] || Object.keys(cfg.config[b].rules)).map((k) => (
            <label key={k} style={{ display: 'grid', gridTemplateColumns: twoPaneColumns(190, narrow, 'start'), gap: 8, alignItems: 'center', margin: '4px 0' }}>
              <span style={{ fontSize: 12, color: 'var(--text2)' }}>{k}</span>
              <input value={(cfg.config[b].rules[k] || []).join(', ')} onChange={(e) => setTok(b, k, e.target.value)}
                style={{ fontSize: 12, padding: '4px 8px', border: '1px solid var(--border)', borderRadius: 6 }} />
            </label>
          ))}
        </div>
      ))}
    </div>
  )
}
