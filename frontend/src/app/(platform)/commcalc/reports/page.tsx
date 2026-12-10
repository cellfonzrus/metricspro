'use client'
import { Fragment, useState, useEffect, useMemo, useRef } from 'react'
import { api, apiDownload, apiFetchBase64, fmt, ORG_ID } from '@/lib/client'
import { usePeriod } from '@/lib/period-context'
import { SendReportButton } from '@/lib/send-report'
import { ExportButtons, type ExportPayload } from '@/lib/export'
import { buildCommissionExport, payloadToCsv, repLabel, type CommissionExportInput, type CommissionTab } from '../_lib/commissionExport'
import { kpiTierPct, tierBadge, type TierDisplay } from '@/lib/tierDisplay'
import { useAuth } from '@/lib/auth-context'
import { carrierMode, payoutRefused } from '@/lib/rbac'
import StandardFilterBar from '@/components/StandardFilterBar'
import {
  emptyStandardFilter, filterRows, optionsFromRows, isStandardFilterActive, sortStandard,
  toggleStandardSort, type StandardFilterValue,
} from '@/lib/standard-filters'
import { SortableTh } from '@/components/SortableTh'
import { RANGE_SORT_FIELDS, REP_SORT_FIELDS } from '../_lib/repIncentiveSort'
import PlanLineBreakdown from '../_lib/PlanLineBreakdown'
import AsDeclaredTable, { type AsDeclared } from '../_lib/AsDeclaredTable'
import { toPlanLine } from '../_lib/planLines'
import { monthBlocks, monthInput, RANGE_MAX_MONTHS, spanMonths, type RangeRow } from '../_lib/repIncentiveRange'
import { multimonthOffered, multimonthRows, useMultimonthStatus } from '../_lib/multimonth'
import { servedAudience } from '../_lib/payoutAudience'
import WhyZeroPanel from '../_lib/WhyZeroPanel'
import AutoCalcNotice from '../_lib/AutoCalcNotice'
import { GoogleRatingChips, GoogleRatingDetail, ratingsText, useGoogleRatings } from '../_lib/googleRatings'
import { sourceLabel } from '@/lib/sourceLabels'
import DrillDownPanel, {
  DrillTileLinks, useDrillTile, type DrillExtraColumn, type DrillPanel, type DrillRow,
} from '@/components/DrillDownPanel'
import { narrowPanel, screenKey, agreesToTheCent } from '@/lib/drill-narrow'

// WHERE EACH OF THESE FIGURES CAME FROM (index §CORE-17.3v). The server serves a panel per figure it
// can stand behind, from commcalc/rep_incentive_drilldown.py, folded over the SAME rep rows this
// table prints — one row per person the month's calculation wrote down, out of the calculated
// rep-commission snapshot. `GET /commissions/{period}` is a bare JSON list with nowhere to hang a
// `drilldown` key, so the panels come from `…/drilldown` beside it.
//
// THIS PAGE FOLDS ITS OWN FIGURES IN THE BROWSER, so every panel is NARROWED to the rows the
// standard filter bar leaves on screen (lib/drill-narrow, index §CORE-17.3d) and each figure is read
// OFF its narrowed panel through the shared `agreesToTheCent` gate — the figure and its evidence are
// one fold by construction. ONE predicate narrows every panel, because every row of every panel here
// carries the same person-and-store key. `harness_batch22_drilldown.py` §G fails the build in both
// directions if that changes.
//
// WHAT GETS NO LINK, AND WHY. The INSTALLMENT footer adds two columns at the total, one of which the
// one home does not sum at all, so it has no rows of its own (§CORE-17.3k). The Compensation by Line
// tab prints no total of any kind. The Individual Rep tab is already a drill of its own, to the
// transactions. And the Month range tab folds a rep-MONTH row — the grain comp-trend's own
// declaration already serves — so a second catalogue over it would be two paths to one question; it
// is still owed and the declaration says so rather than this page inventing one.
const REP_DRILL_COLUMNS: DrillExtraColumn[] = [
  { header: 'Store', get: (r: DrillRow) => String(r.fields?.store ?? '—'),
    sortValue: (r: DrillRow) => String(r.fields?.store ?? '') },
  { header: 'Market', get: (r: DrillRow) => String(r.fields?.market ?? '—'),
    sortValue: (r: DrillRow) => String(r.fields?.market ?? '') },
  { header: 'Tier', get: (r: DrillRow) => String(r.fields?.tier ?? '—'),
    sortValue: (r: DrillRow) => Number(r.fields?.tier ?? 0) },
  { header: 'Payout', get: (r: DrillRow) => String(r.fields?.payout ?? '—'),
    sortValue: (r: DrillRow) => Number(r.fields?.payout ?? 0) },
]

interface Rep {
  epay_salesperson: string
  storeops_name: string
  store: string
  tier: number
  kpis_met: number
  total_kpis: number
  premium_acts: number
  byod_acts: number
  upgrade_acts: number
  premium_comm: number
  byod_comm: number
  upgrade_comm: number
  acc_comm: number
  setup_fee_comm: number
  trade_in_comm: number
  acima_comm: number
  subtotal: number
  total_payout: number
  residual_installment_comm?: number   // multi-month installment pay from the RESIDUAL (raw_mi) engine
  installment_comm_sale?: number       // multi-month installment pay from the SALE-triggered ledger
                                       // (compute_sale_installments) — the one /commission-explain itemizes
  carrier_statement_comm?: number
  plan_comm?: number                    // configurable Commission Plan pay (non-Boost carriers, mig 059)
  plan_name?: string
  final_payout?: number                 // total_payout − chargeback_items deducted − ops chargebacks (backend)
  chargeback_deduction?: number
  ops_chargeback_deduction?: number     // POSTED ops-accountability chargebacks (retail-ops), commission-applied (net of overflow)
  ops_chargeback_lines?: {
    label: string; amount: number; reason: string; incident_date: string; store: string; status: string
    gross_amount?: number; covered_amount?: number | null; remainder?: number
    overflow?: 'payroll' | 'next_cycle' | null; overflow_period?: string | null
  }[]
  // WHETHER THE NAMED SLICES ABOVE ARE FIGURES AT ALL (§COMMCALC-09). Stamped by the server; absent
  // on an older payload, which `sliceRecorded` reads as 'recorded' so nothing changes for a row that
  // was itemised.
  payout_slice_basis?: string | null
  payout_slice_reason?: string | null
}

const TABS = [
  { id: 'breakdown', label: '👥 Rep Breakdown' },
  { id: 'individual', label: '📄 Individual Rep' },
  { id: 'compensation', label: '💰 Compensation by Line' },
  { id: 'range', label: '📅 Month range' },
]

// the carrier diagnostic this report links to (registered in backend payout_audience.MANAGER_ONLY_SURFACES)
const EXPLAIN_PAGE = '/commcalc/commission-explain'

// A NAMED SLICE NOBODY COMPUTED IS NOT $0.00 EARNED (owner 2026-10-15, §COMMCALC-09).
// `payout_slice_basis` is stamped by the server on every rep row (commcalc/payout_slice_evidence —
// the one home; this file decides nothing, it only reads the verdict). A row whose basis is not
// 'recorded' has a correct `total_payout` and a breakdown that was never written, so each slice reads
// as a dash with the reason rather than as zero dollars.
type SliceRow = { payout_slice_basis?: string | null; payout_slice_reason?: string | null }
const sliceRecorded = (r: SliceRow | null | undefined) =>
  String(r?.payout_slice_basis || 'recorded') === 'recorded'
const sliceReason = (r: SliceRow | null | undefined) =>
  (sliceRecorded(r) ? '' : String(r?.payout_slice_reason || ''))
const slice = (r: SliceRow, v: number | string | null | undefined, f: (n: number) => string) =>
  sliceRecorded(r) ? f(Number(v) || 0) : '—'

// ── PLAN-MODE (non-Boost) drill labels — mirrored from commission-explain/page.tsx so the same
// installment status/basis reads identically on both surfaces. Display only.
const PLAN_BASIS: Record<string, string> = {
  flat_per_unit: '$/unit', pct_gp: '% GP', pct_mrc: '% MRC',
  pct_price_over_cost: '% (price−cost)', flat: 'flat bonus',
}
const INST_REASON_LABEL: Record<string, string> = {
  paid: 'Paid', no_mi_match: `Held — dealer not paid (not on the ${sourceLabel('raw_mi')})`,
  line_inactive: 'Held — line inactive', residual_not_received: 'Held — residual not received',
  activation_payment_missing: 'Held — no first-month payment', withheld: 'Held',
  held_stored: 'Held — stored row (see rep explain)',
}

export default function ReportsPage() {
  const { period } = usePeriod()
  const { carriers, permissions } = useAuth()
  const isBoost = carrierMode(carriers) === 'boost'   // non-Boost carriers pay via plans, not KPI tiers
  // the commission-explain diagnostic is a CARRIER surface (index §6m): the server refuses it to anyone without the
  // carrier permission and /me lists it in refused_pages — so every link to it here asks payoutRefused first
  const explainOpen = !payoutRefused(permissions, EXPLAIN_PAGE)
  const [reps, setReps] = useState<Rep[]>([])
  const [loading, setLoading] = useState(true)
  const [tab, setTab] = useState('breakdown')
  const [selectedRep, setSelectedRep] = useState('')
  // RULE FIVE (§3d) standard filter — period stays global (usePeriod), so the bar renders store(s)/market/
  // rep(s) multi. Options come from the already-org-scoped rep rows (pick-don't-type); `market` is stamped
  // on each row by the backend (store_mapping resolver).
  const [filt, setFilt] = useState<StandardFilterValue>(emptyStandardFilter())
  const [cfg, setCfg] = useState<any>({})
  const [chargebacks, setChargebacks] = useState<any[]>([])
  const [drillComp, setDrillComp] = useState<string | null>(null)   // clicked commission component
  const [drillData, setDrillData] = useState<any>(null)
  const [drillBusy, setDrillBusy] = useState(false)
  const drillReq = useRef('')     // latest in-flight `${rep}|${period}` for the BOOST drill (INFO-4)
  // PLAN-MODE drill (non-Boost carriers). The Boost rows below drill through /commission-drill, which
  // replays raw_sales through the BOOST component classification — for a plan-mode rep those component
  // columns are zeroed by calculator.py, so that endpoint would show real transactions next to
  // misleading $0. Plan-mode therefore drills through /commission-explain, which IS carrier-mode aware
  // and is the same source the 🔬 "How was this calculated?" page already uses.
  const [planDrill, setPlanDrill] = useState<null | 'plan' | 'multimonth'>(null)
  const [explain, setExplain] = useState<any>(null)
  const [explainBusy, setExplainBusy] = useState(false)
  const explainReq = useRef('')   // latest in-flight `${rep}|${period}` — late replies are dropped
  // attach-plan dropdown + one-click identity link (owner directive 2026-08-22, PR #61 parity). The
  // owner reported the attach option "does not exist" on THIS report — it was only ever added to
  // /commcalc/commission-explain. `plans` is the pick-don't-type list of incentive plans; `assigning`
  // /`linking` are the in-flight flags. Mirrors commission-explain/page.tsx endpoints + shapes exactly.
  const [plans, setPlans] = useState<any[]>([])
  const [assigning, setAssigning] = useState(false)
  const [linking, setLinking] = useState(false)
  // §CORE-17.3v — the rows behind each figure, served beside the bare-list commissions read.
  const [drill, setDrill] = useState<Record<string, DrillPanel>>({})
  // WHICH BANDS EACH REP IS ON (§COMMCALC-116), keyed by the feed's own spelling. Its own request,
  // like the drill panels: a failure costs the Tier cell its words and never the report.
  const [tierByRep, setTierByRep] = useState<Record<string, TierDisplay>>({})

  useEffect(() => {
    api(`/api/v1/commcalc/commissions/${encodeURIComponent(period)}?org_id=${ORG_ID}`)
      .then(setReps).catch(console.error).finally(() => setLoading(false))
    api(`/api/v1/commcalc/config/${encodeURIComponent(period)}?org_id=${ORG_ID}`)
      .then(setCfg).catch(console.error)
    api(`/api/v1/commcalc/chargebacks/${encodeURIComponent(period)}?org_id=${ORG_ID}`)
      .then(setChargebacks).catch(console.error)
    // The rows behind the figures (§CORE-17.3v). Its own request because the commissions read is a
    // bare list; a failure here costs the drill links and never the report.
    api(`/api/v1/commcalc/commissions/${encodeURIComponent(period)}/drilldown?org_id=${ORG_ID}`)
      .then(d => setDrill((d?.drilldown || {}) as Record<string, DrillPanel>)).catch(() => setDrill({}))
    api(`/api/v1/commcalc/rep-tier-targets/${encodeURIComponent(period)}?org_id=${ORG_ID}`)
      .then(d => setTierByRep(Object.fromEntries(
        ((d?.reps || []) as { rep?: string; tier_display?: TierDisplay }[])
          .filter(r => r.rep && r.tier_display)
          .map(r => [String(r.rep).trim().toUpperCase(), r.tier_display as TierDisplay]))))
      .catch(() => setTierByRep({}))
  }, [period])

  // Incentive plans available to attach (pick-don't-type). Fetched once; drives the dropdown shown when
  // a rep has no plan attached. Degrades to an empty list (no dropdown) if the endpoint isn't ready.
  useEffect(() => {
    api(`/api/v1/commcalc/commission-plans?org_id=${ORG_ID}`)
      .then(d => setPlans((d?.plans || []) as any[])).catch(() => setPlans([]))
  }, [])

  async function toggleChargeback(itemId: string, deduct: boolean) {
    setChargebacks(cbs => cbs.map(c => c.id === itemId ? { ...c, deduct } : c))
    try {
      await api(`/api/v1/commcalc/chargebacks/${itemId}?org_id=${ORG_ID}`, {
        method: 'PUT', body: JSON.stringify({ deduct }),
      })
      // Refresh commissions so payout reflects the change
      const updated = await api(`/api/v1/commcalc/commissions/${encodeURIComponent(period)}?org_id=${ORG_ID}`)
      setReps(updated)
    } catch (e) { console.error(e) }
  }

  const repList  = useMemo(() => [...new Set(reps.map(r => r.epay_salesperson))].sort(), [reps])   // Individual-rep tab picker
  // Standard-bar options straight from the loaded (org-scoped) rows — stores/markets/reps present.
  const acc = { store: (r: Rep) => r.store, market: (r: Rep) => (r as any).market, rep: (r: Rep) => r.epay_salesperson }
  const opts = useMemo(() => optionsFromRows(reps, acc), [reps])   // eslint-disable-line react-hooks/exhaustive-deps
  // FILTERED set drives the breakdown + compensation tables, the header tiles, AND the CSV export (WYSIWYG).
  // ORDERED, THEN EVERYTHING DOWNSTREAM. The sort is applied HERE, inside the one memo every other
  // consumer reads — the two tables, the header tiles, the drill narrowing and the CSV/XLSX export —
  // so the order on screen is the order that exports, with nothing to keep in step (§CORE-28).
  const filtered = useMemo(() => sortStandard(filterRows(reps, filt, acc), filt, REP_SORT_FIELDS), [reps, filt])   // eslint-disable-line react-hooks/exhaustive-deps
  const totalPayout = filtered.reduce((s, r) => s + (r.total_payout || 0), 0)
  const filterActive = isStandardFilterActive(filt)

  // THE PANELS, NARROWED TO THE PEOPLE ON SCREEN — matched on the person-and-store key the server
  // served with every drill row, built here with the SAME helper that builds it there so neither
  // side spells the key shape.
  const shownReps = useMemo(
    () => new Set(filtered.map(r => screenKey({ epay_salesperson: r.epay_salesperson, store: r.store }))),
    [filtered])
  const narrowed = useMemo(() => {
    const out: Record<string, DrillPanel> = {}
    Object.keys(drill).forEach(k => {
      const p = narrowPanel(drill[k], (_r: DrillRow, key: string) => key === '' || shownReps.has(key))
      if (p) out[k] = p
    })
    return out
  }, [drill, shownReps])
  // THIS PAGE'S OWN FOLD, per panel key — what the gate compares each panel against. A figure the
  // page does not fold is not in here and is simply not offered, rather than offered ungated.
  const folded: Record<string, number> = {
    total_payout: totalPayout,
    subtotal: filtered.reduce((s, r) => s + (r.subtotal || 0), 0),
  }
  // Each figure reads off its narrowed panel where the two agree to the cent, through the SHARED
  // gate, and keeps this page's own fold where they do not. A disagreement costs the drill link,
  // never the number — which is exactly what happens on a month whose breakdown was never computed,
  // because the page adds a never-computed Subtotal in at zero and the panel refuses to.
  const repTile = (k: string): number => {
    const n = folded[k] || 0
    return agreesToTheCent(narrowed[k], n) ? Number(narrowed[k]?.figure?.amount ?? n) : n
  }
  const repDrill = useDrillTile(
    narrowed, (k, p) => !(k in folded) || agreesToTheCent(p, folded[k] || 0))

  // ── MONTH RANGE tab (owner 2026-09-25) — default window: the last three months ending this month ──
  const [rangeFrom, setRangeFrom] = useState(() => monthInput(new Date(), 2))
  const [rangeTo, setRangeTo] = useState(() => monthInput(new Date(), 0))
  const [rangeData, setRangeData] = useState<{ months: string[]; rows: RangeRow[] } | null>(null)
  const [rangeBusy, setRangeBusy] = useState(false)
  const [rangeErr, setRangeErr] = useState('')
  const rangeSpan = spanMonths(rangeFrom, rangeTo)
  async function loadRange() {
    setRangeBusy(true); setRangeErr('')
    try {
      const d = await api(`/api/v1/commcalc/commissions-range?period_from=${encodeURIComponent(rangeFrom)}&period_to=${encodeURIComponent(rangeTo)}&org_id=${ORG_ID}`)
      setRangeData({ months: d?.months || [], rows: (d?.rows || []) as RangeRow[] })
    } catch (e: any) { setRangeData(null); setRangeErr(String(e?.message || e)) } finally { setRangeBusy(false) }
  }
  // ONE EMPLOYEE over the range (owner 2026-09-26, index §6j): the SAME statement endpoint as "Download
  // statement", given period_from / period_to — each month IS that month's statement; the server decides the
  // audience from who is looking (a rep: their own, paid rows only; a manager: the full one).
  const [rangeRep, setRangeRep] = useState('')
  const rangeRepOptions = useMemo(() => {
    const names = new Set<string>()
    for (const r of (rangeData?.rows || []) as any[]) { const n = repLabel(r); if (n) names.add(n) }
    if (!names.size) for (const r of reps) { const n = repLabel(r); if (n) names.add(n) }
    return [...names].sort((a, b) => a.localeCompare(b))
  }, [rangeData, reps])
  const rangeRepPick = rangeRep && rangeRepOptions.includes(rangeRep) ? rangeRep : (rangeRepOptions[0] || '')
  // The months in the loaded range whose rows carry no computed breakdown, in range order — read off
  // the server's per-row verdict (§COMMCALC-09), never re-decided here.
  const notRecordedMonths = useMemo(() => {
    const out: string[] = []
    for (const r of (rangeData?.rows || []) as RangeRow[]) {
      const m = String(r?.range_month || r?.period || '')
      if (m && !sliceRecorded(r) && !out.includes(m)) out.push(m)
    }
    return out
  }, [rangeData])
  // The window controls themselves, so they can render INSIDE the standard bar (see its `right` prop).
  const rangeWindowControls = (
    <>
      <label style={{ fontSize: 12, color: 'var(--text2)', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
        From month
        <input type="month" className="input" style={{ fontSize: 13, padding: '6px 9px' }} value={rangeFrom}
          max={rangeTo || undefined} onChange={e => setRangeFrom(e.target.value)} />
      </label>
      <label style={{ fontSize: 12, color: 'var(--text2)', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
        To month
        <input type="month" className="input" style={{ fontSize: 13, padding: '6px 9px' }} value={rangeTo}
          min={rangeFrom || undefined} onChange={e => setRangeTo(e.target.value)} />
      </label>
      <button className="btn btn-primary" style={{ fontSize: 13 }}
        disabled={rangeBusy || !rangeSpan || rangeSpan > RANGE_MAX_MONTHS}
        onClick={loadRange}>{rangeBusy ? 'Loading…' : 'Show months'}</button>
      <span style={{ fontSize: 12, color: rangeSpan > RANGE_MAX_MONTHS || !rangeSpan ? 'var(--c-fg-b91c1c)' : 'var(--text3)' }}>
        {!rangeSpan ? 'Pick a from-month on or before the to-month.'
          : rangeSpan > RANGE_MAX_MONTHS ? `${rangeSpan} months — the most one page shows is ${RANGE_MAX_MONTHS}.`
            : `${rangeSpan} month${rangeSpan === 1 ? '' : 's'} · up to ${RANGE_MAX_MONTHS} on one page`}
      </span>
    </>
  )

  function downloadRangeStatement(fmt: 'pdf' | 'csv') {
    if (!rangeRepPick) { alert('Pick an employee.'); return }
    apiDownload(`/api/v1/commcalc/commission-statement?rep=${encodeURIComponent(rangeRepPick)}`
      + `&period_from=${encodeURIComponent(rangeFrom)}&period_to=${encodeURIComponent(rangeTo)}&fmt=${fmt}&org_id=${ORG_ID}`)
      .catch(e => alert(`Could not generate the statement: ${e?.message || e}`))
  }
  // the standard filter applies to the range exactly as to the single-month tabs (same accessors)
  // …and so does the sort. `monthBlocks` keeps the row order it is handed, so sorting BEFORE the
  // grouping orders the rows inside each month's section — which is the grain the owner was looking
  // at when he asked for this ("the month range shows, i need it to be sorted by employee store").
  const rangeView = useMemo(() => monthBlocks(
    sortStandard(filterRows((rangeData?.rows || []) as any[], filt, acc as any), filt, RANGE_SORT_FIELDS) as RangeRow[],
    rangeData?.months || []),
    [rangeData, filt])   // eslint-disable-line react-hooks/exhaustive-deps

  // SORT BY, ONE STATE, TWO AFFORDANCES (§CORE-28). The bar's dropdown and a click on a column header
  // read and write the SAME `filt.sort`, so they can never show different orders; which columns are
  // offered depends on the tab, because the range table's grain is a rep-MONTH and it carries no
  // market. The transition (asc → desc → off) is `table-sort.nextSort` via `toggleStandardSort` —
  // this page owns no sorting rule of its own.
  const sortFieldsForTab = tab === 'range' ? RANGE_SORT_FIELDS : REP_SORT_FIELDS
  const onSort = (f: string) => setFilt(toggleStandardSort(filt, f))
  const sortState = filt.sort ?? null

  const currentRep = reps.find(r => r.epay_salesperson === selectedRep) || reps[0]
  // ── GOOGLE STORE RATING (owner 2026-08-06) — display-only, NON-money ───────────────────────────
  // ONE batched summary call for the reps currently on screen (the FILTERED set + whoever the
  // Individual tab is showing), never one call per row. Renders nothing at all until mod-people's
  // google-reviews endpoints are live, so today's page is byte-identical. Chips attach to the same
  // filtered rows the table and the export use, so all three can never disagree (RULE FIVE/FOUR).
  const ratingNames = useMemo(
    () => [...filtered.map(r => r.storeops_name || r.epay_salesperson),
           ...(currentRep ? [currentRep.storeops_name || currentRep.epay_salesperson] : [])],
    [filtered, currentRep])
  const { ratingsFor: googleFor, hasAny: hasGoogle } = useGoogleRatings(ratingNames)
  const currentRepName = currentRep ? (currentRep.storeops_name || currentRep.epay_salesperson) : ''
  // repLabel(row) → one export cell. Built ONLY from what is on screen; empty ⇒ the export column
  // disappears entirely (see commissionExport.ratingCol).
  const ratingByRep = useMemo(() => {
    if (!hasGoogle) return undefined
    const out: Record<string, string> = {}
    const add = (r?: Rep) => {
      if (!r) return
      const label = r.storeops_name || r.epay_salesperson
      const txt = ratingsText(googleFor(label))
      if (txt) out[label] = txt
    }
    filtered.forEach(add)
    add(currentRep)
    return Object.keys(out).length ? out : undefined
  }, [filtered, currentRep, hasGoogle, googleFor])
  // Show the Installment column only when a rep actually has multi-month / Total-carrier pay (keeps the
  // Boost view unchanged). residual_installment_comm + carrier_statement_comm are already inside Payout.
  // repLabel(row) → the Tier cell's words, built exactly as ratingByRep is and from the SAME served
  // block the screen shows, so the export is WYSIWYG here too (§COMMCALC-116).
  const tierTextByRep = useMemo(() => {
    const out: Record<string, string> = {}
    const add = (r?: Rep) => {
      if (!r) return
      const label = r.storeops_name || r.epay_salesperson
      out[label] = tierBadge(tierByRep[String(r.epay_salesperson || '').trim().toUpperCase()], r).text
    }
    filtered.forEach(add)
    add(currentRep)
    return Object.keys(out).length ? out : undefined
  }, [filtered, currentRep, tierByRep])
  const instOf = (r: Rep) => (r.residual_installment_comm || 0) + (r.carrier_statement_comm || 0)
  const hasInstallment = filtered.some(r => instOf(r) !== 0)

  // ── Gate-1 MINOR-2: multi-month installments come from TWO engines, and the plan drill itemizes ONE ──
  // `installment_comm_sale` = the SALE-triggered ledger (compute_sale_installments) — exactly what the
  // drill modal lists per device. `residual_installment_comm` = the raw_mi RESIDUAL engine, which pays off
  // carrier residual rows and therefore has no sale lines for that modal to show. The card used to print
  // the residual column above a modal telling the sale-triggered story, so on a residual-path tenant the
  // number and the explanation disagreed. Each POPULATED component now gets its own labelled row and the
  // clickable one is the component the modal is actually about.
  // DISPLAY ONLY — nothing stored changes: both columns are already summed into total_payout by the
  // backend (`base + inst + sale_inst`), and the modal's reconciliation strip still prints both.
  const instSale  = currentRep?.installment_comm_sale || 0        // itemized by the drill modal
  const instResid = currentRep?.residual_installment_comm || 0    // raw_mi residual engine — not itemized
  // THE multi-month predicate (owner 2026-09-25: "if multi month is not confgured then it should not be shown
  // as an available option"). A non-zero amount always shows; the $0 sale-triggered row — the drill path — is
  // offered only when the org has multi-month configured (multimonthRows, _lib/multimonthOffer.ts).
  const mmStatus = useMultimonthStatus([period])
  const { sale: showSaleRow, resid: showResidRow } = multimonthRows(mmStatus, instSale, instResid)

  const COMP_LABEL: Record<string, string> = { premium: 'Premium Activations', byod: 'BYOD Activations', upgrade: 'Device Upgrades', accessories: 'Accessories', setup: 'Setup Fees', acima: 'ACIMA Lease' }

  // ── EXPORTS (owner bug 2026-08-04: “exporting ONE employee sent EVERY employee’s pay”) ─────────
  // Root cause + the WYSIWYG contract live in _lib/commissionExport.ts, which is a PURE module
  // precisely so the scope rule ("individual tab exports the selected rep ALONE") can be proven by
  // frontend/tools/commission-export-proof.mjs instead of only argued in a comment.
  // READ-PATH ONLY — no rate, tier, plan rule or stored payout is touched.
  const exportInput = (): CommissionExportInput => ({
    tab: tab as CommissionTab, period, isBoost, reps, filtered, currentRep: currentRep || null,
    filt, cfg, chargebacks, hasInstallment, ratingByRep, tierTextByRep,
    multimonthRowsFor: (s: number, r: number) => multimonthRows(mmStatus, s, r),
  })
  // the MONTH RANGE tab exports what it shows: one row per rep per month + each month's subtotal + the total
  const rangePayload = (): ExportPayload => {
    const out: any[] = []
    for (const b of rangeView.blocks) {
      for (const r of b.rows) out.push({ month: b.month, rep: r.storeops_name || r.epay_salesperson, store: r.store,
        pa: r.premium_acts ?? 0, ba: r.byod_acts ?? 0, ua: r.upgrade_acts ?? 0, subtotal: r.subtotal,
        payout: r.total_payout, final: r.final_payout ?? r.total_payout })
      if (b.rows.length) out.push({ month: b.month, rep: `Subtotal · ${b.totals.reps} reps`, store: '',
        pa: b.totals.premium_acts, ba: b.totals.byod_acts, ua: b.totals.upgrade_acts, subtotal: b.totals.subtotal,
        payout: b.totals.total_payout, final: b.totals.final_payout })
    }
    const g = rangeView.grand
    out.push({ month: 'Total', rep: '', store: '', pa: g.premium_acts, ba: g.byod_acts, ua: g.upgrade_acts,
      subtotal: g.subtotal, payout: g.total_payout, final: g.final_payout })
    const months = rangeData?.months || []
    return {
      title: 'Rep Incentive Report — month range',
      subtitle: months.length ? `${months[0]} – ${months[months.length - 1]}` : '',
      filename: `rep-incentive-${rangeFrom}-to-${rangeTo}`,
      sheets: [{ name: 'Month range', rows: out, columns: [
        { header: 'Month', get: (x: any) => x.month }, { header: 'Rep', get: (x: any) => x.rep },
        { header: 'Store', get: (x: any) => x.store }, { header: 'PA', get: (x: any) => x.pa },
        { header: 'BA', get: (x: any) => x.ba }, { header: 'UA', get: (x: any) => x.ua },
        { header: 'Subtotal', get: (x: any) => x.subtotal, money: true },
        { header: 'Payout', get: (x: any) => x.payout, money: true },
        { header: 'Final', get: (x: any) => x.final, money: true },
      ] }],
    }
  }
  const buildPayload = (): ExportPayload => tab === 'range' ? rangePayload() : buildCommissionExport(exportInput())
  function downloadCSV() {
    const p = buildPayload()
    const a = document.createElement('a')
    a.href = 'data:text/csv;charset=utf-8,' + encodeURIComponent(payloadToCsv(p))
    a.download = `${p.filename}.csv`; a.click()
  }
  // ── ITEMIZED COMMISSION STATEMENT PDF (server-rendered, richer than the jsPDF table export) ────────
  // A DIFFERENT document from the CSV/Excel/PDF table above: the per-rep line-by-line "what YOU earned"
  // statement (backend commission_statement.py). WYSIWYG scope is preserved — Individual tab downloads
  // the selected rep ALONE; the team tabs download exactly the FILTERED rep set the CSV/Excel export uses,
  // in the same order. The rep NAME passed is the SAME expression the explain/drill flow uses
  // (repLabel = storeops_name || epay_salesperson), so it resolves identically in explain_rep.
  function downloadStatement() {
    const r = currentRep
    if (!r) return
    apiDownload(`/api/v1/commcalc/commission-statement?rep=${encodeURIComponent(repLabel(r))}&period=${encodeURIComponent(period)}&org_id=${ORG_ID}`)
      .catch(e => alert(`Could not generate statement: ${e?.message || e}`))
  }
  function downloadAllStatements() {
    const names = filtered.map(repLabel).filter(Boolean)
    if (!names.length) { alert('No reps to export for the current filter.'); return }
    apiDownload(`/api/v1/commcalc/commission-statements?period=${encodeURIComponent(period)}&reps=${encodeURIComponent(names.join(','))}&org_id=${ORG_ID}`)
      .catch(e => alert(`Could not generate statements: ${e?.message || e}`))
  }
  // Send the selected rep's server-rendered statement PDF through the shared /notify/send-file modal
  // (SendReportButton serverFiles path). Same rep-name expression as downloadStatement, so it resolves
  // identically in explain_rep.
  async function currentRepStatementFiles() {
    const r = currentRep
    if (!r) return []
    const name = repLabel(r)
    const b64 = await apiFetchBase64(`/api/v1/commcalc/commission-statement?rep=${encodeURIComponent(name)}&period=${encodeURIComponent(period)}&org_id=${ORG_ID}`)
    const safe = `${name}-${period}`.replace(/[^\w]+/g, '-').replace(/^-|-$/g, '').toLowerCase()
    return [{ filename: `commission-statement-${safe}.pdf`, mime: 'application/pdf', content_b64: b64 }]
  }
  // Cheap title for the Send modal's header (buildPayload() itself only runs on click).
  const exportTitle = tab === 'individual'
    ? `Incentive Statement — ${currentRep ? repLabel(currentRep) : 'no rep selected'}`
    : tab === 'compensation' ? 'Compensation by Line'
    : tab === 'range' ? 'Rep Incentive Report — month range' : 'Rep Incentive Report'

  function openDrill(comp: string) {
    setDrillComp(comp)
    const rep = currentRep?.storeops_name || currentRep?.epay_salesperson || ''
    // Gate-1 INFO-4 — the cache used to be keyed by REP ONLY, so switching the period and reopening the
    // same rep's drill replayed the PREVIOUS period's transactions under the new period's header. Key +
    // tag are now `rep|period`, mirroring the plan drill (explainReq / explainFresh).
    if (drillData && drillData._rep === rep && drillData._period === period) return   // already loaded
    const key = `${rep}|${period}`
    drillReq.current = key                          // only the LATEST request may land
    setDrillData(null); setDrillBusy(true)
    api(`/api/v1/commcalc/commission-drill?org_id=${ORG_ID}&period=${encodeURIComponent(period)}&rep=${encodeURIComponent(rep)}`)
      .then((d: any) => { if (drillReq.current === key) setDrillData({ ...d, _rep: rep, _period: period }) })
      .catch(e => { if (drillReq.current === key) setDrillData({ error: String(e?.message || e), _rep: rep, _period: period }) })
      .finally(() => { if (drillReq.current === key) setDrillBusy(false) })
  }
  const drillStyle = { cursor: 'pointer' } as React.CSSProperties

  // ── PLAN-MODE drill (display-only; no calc, no writes) ───────────────────────────────────────────
  // org_id is NOT pinned here: client.ts appends the ACTING org as a query param (contract §2), so a
  // super-admin acting as a tenant drills that tenant's data, never the house org's.
  // the rep the drill is about — ALSO the freshness key for the async response (see MINOR-1 below)
  const drillRep = currentRep?.storeops_name || currentRep?.epay_salesperson || ''
  function openPlanDrill(which: 'plan' | 'multimonth') {
    setPlanDrill(which)
    const rep = drillRep
    if (!rep) return
    // cache per rep+period — but NEVER cache a failure, so a retry actually re-fetches
    if (explain && !explain.error && explain._rep === rep && explain._period === period) return
    const key = `${rep}|${period}`
    explainReq.current = key                       // only the LATEST request may land
    setExplain(null); setExplainBusy(true)
    api(`/api/v1/commcalc/commission-explain?period=${encodeURIComponent(period)}&rep=${encodeURIComponent(rep)}`)
      .then((d: any) => { if (explainReq.current === key) setExplain({ ...d, _rep: rep, _period: period }) })
      .catch(e => { if (explainReq.current === key) setExplain({ error: String(e?.message || e), _rep: rep, _period: period }) })
      .finally(() => { if (explainReq.current === key) setExplainBusy(false) })
  }

  // ── ATTACH-PLAN / IDENTITY-LINK (owner directive 2026-08-22) — mirrors commission-explain/page.tsx ──
  // No payout math here: both actions write through the STANDARD assignment/alias endpoints the calc
  // already consumes, then run a single-rep recompute (the same values a full Run Calculation would
  // store for this rep) and reload this page's rep data + live explain payload.
  //
  // The rep the write targets is `drillRep` (= currentRep.storeops_name || epay_salesperson) — the same
  // roster value this page already sends to /commission-explain and /recompute — so the employee-scope
  // assignment round-trips and the engine name-bridge matches it to the rep's POS sales. `?org_id=` on
  // the query string is substituted for the acting tenant by client.ts (substituteHouseOrg), so this is
  // correct for a super-admin acting as a tenant too.
  async function refreshRepData() {
    const rep = drillRep
    try {
      const updated = await api(`/api/v1/commcalc/commissions/${encodeURIComponent(period)}?org_id=${ORG_ID}`)
      setReps(updated)   // refreshes currentRep.plan_name → the Plan-based Payout card + breakdown table
    } catch (e) { console.error(e) }
    if (!rep) return
    // Re-fetch the live explain payload for the current rep so the drill modal's diagnosis panel clears.
    const key = `${rep}|${period}`
    explainReq.current = key
    setExplain(null); setExplainBusy(true)
    try {
      const d: any = await api(`/api/v1/commcalc/commission-explain?period=${encodeURIComponent(period)}&rep=${encodeURIComponent(rep)}`)
      if (explainReq.current === key) setExplain({ ...d, _rep: rep, _period: period })
    } catch (e: any) {
      if (explainReq.current === key) setExplain({ error: String(e?.message || e), _rep: rep, _period: period })
    } finally {
      if (explainReq.current === key) setExplainBusy(false)
    }
  }

  // Attach an incentive plan to THIS rep (employee-scope assignment under the rep's roster value),
  // then recompute only this rep and refresh. `replace_existing:true` keeps re-attach idempotent.
  async function attachPlan(planId: string) {
    const rep = drillRep
    if (!planId || !rep) return
    setAssigning(true)
    try {
      await api(`/api/v1/commcalc/commission-plans/bulk-assign?org_id=${ORG_ID}`, {
        method: 'POST',
        body: JSON.stringify({ plan_id: planId, people: [rep], replace_existing: true }),
      })
      await api(`/api/v1/commcalc/recompute-rep?org_id=${ORG_ID}`, {
        method: 'POST',
        body: JSON.stringify({ period, rep }),
      })
      await refreshRepData()
    } catch (e: any) {
      alert(`Could not attach plan: ${e?.message || e}`)
    } finally {
      setAssigning(false)
    }
  }

  // One-click identity link: the rep's POS/ePay spelling and the roster name a plan is assigned under
  // are the same person, but the engine compares them exactly. Write alias = POS spelling → canonical =
  // the roster name through the standard /rep-aliases endpoint (feeds the money path's name-bridge), then
  // recompute this rep so the plan attaches immediately. No payout math is touched.
  async function linkAlias(posName: string, canonical: string) {
    posName = (posName || '').trim(); canonical = (canonical || '').trim()
    const rep = drillRep
    if (!posName || !canonical || !rep) return
    setLinking(true)
    try {
      await api(`/api/v1/commcalc/rep-aliases?org_id=${ORG_ID}`, {
        method: 'POST',
        body: JSON.stringify({ canonical, aliases: [posName] }),
      })
      await api(`/api/v1/commcalc/recompute-rep?org_id=${ORG_ID}`, {
        method: 'POST',
        body: JSON.stringify({ period, rep }),
      })
      await refreshRepData()
    } catch (e: any) {
      alert(`Could not link names: ${e?.message || e}`)
    } finally {
      setLinking(false)
    }
  }

  // Gate-1 MINOR-1 — stale-response race: open rep A, close mid-flight, open rep B; a late reply for A
  // must NEVER render under B's header. Every render path reads the response only when it is TAGGED for
  // the CURRENT rep+period. The error path uses the same gate, so an error for the current rep still
  // shows (with Retry) while a stale one cannot. explainReq drops the late reply at the source too, so
  // the modal keeps showing "Loading…" instead of flashing an empty state while the fresh call is in
  // flight.
  const explainFresh = explain && explain._rep === drillRep && explain._period === period ? explain : null
  const explainOk  = explainFresh && !explainFresh.error ? explainFresh : null
  const explainPc  = explainOk?.plan_component || null
  const explainMm  = explainOk?.multimonth_component || null
  // EXEC-MTD basis breakdown (mig 298/299): present ONLY when this rep's plan pays from Executive MTD.
  // It is the authoritative per-category math (rules don't generate this plan's pay), so we render it in
  // place of the "no rule matched" message for those reps.
  const explainMtd = explainOk?.mtd_breakdown || null
  const explainRec = explainOk?.reconciliation || null
  // Gate-1 INFO-4 — the BOOST drill gets the SAME rep+period render gate (declared here because it reuses
  // `drillRep` above). openDrill() tags its payload with the identical rep expression, so for a fresh
  // fetch drillFresh === drillData and the Boost modal renders exactly what it rendered before; what it
  // can no longer do is render a payload fetched for a DIFFERENT period (or rep).
  const drillFresh = drillData && drillData._rep === drillRep && drillData._period === period ? drillData : null
  const drillOk    = drillFresh && !drillFresh.error ? drillFresh : null
  // per-rule matched sale lines (same shape commission-explain/page.tsx maps into planRows)
  const planLineRows = useMemo(() => {
    const out: any[] = []
    // ONE mapper (planLines.toPlanLine) for both surfaces — the event stamp rides along untouched
    for (const r of (explainPc?.rules || [])) for (const l of (r.lines || []))
      out.push(toPlanLine(r, l, PLAN_BASIS))
    return out
  }, [explainPc])
  // rules that matched NOTHING — the honest "why is this $0" answer for a plan-mode rep
  const planDeadRules = useMemo(
    () => (explainPc?.rules || []).filter((r: any) => !(r.matched_lines || 0)), [explainPc])
  // per-device installments with month / status / hold reason
  const instLineRows = useMemo(() => {
    const out: any[] = []
    for (const d of (explainMm?.devices || [])) for (const i of (d.installments || []))
      // ONE consistent label (owner 2026-07-27): DEVICE — RATE PLAN — MRC, resolved by the engine, so
      // this drill never shows the phone on one row and the rate plan on the next.
      out.push({ imei: d.imei, mdn: d.mdn, product: i.label || d.label || d.product,
        device_category: i.device_category || d.device_category, month_index: i.month_index,
        pay_period: i.pay_period, status_label: INST_REASON_LABEL[i.hold_reason] || i.status,
        hold_detail: i.hold_detail, amount: i.amount, withheld_amount: i.withheld_amount,
        mrc_at_pay: i.mrc_at_pay, paid: i.status === 'paid' })
    return out
  }, [explainMm])

  // ★ WHICH BANDS THIS REP IS ON (owner 2026-12-09, §COMMCALC-116) ★ This badge printed
  // `Math.round((tier || 0) * 100)%` for every tenant, so a plan tenant's stored 1.0 — the identity
  // element of a multiplication the plan engine never performs — read as a full 100% score. It now
  // takes the ROW and asks the shared reader, which answers with the rep's real bands when the
  // server composed them, the KPI score when that is what the stored tier is, and a dash otherwise.
  // The colour is cosmetic and is only applied where there IS a score to colour.
  function TierBadge({ r }: { r: Rep }) {
    const b = tierBadge(tierByRep[String(r.epay_salesperson || '').trim().toUpperCase()], r)
    const pct = kpiTierPct(r)
    const cls = b.kind !== 'kpi' ? (b.kind === 'bands' ? 'badge-green' : '')
      : pct !== null && pct >= 100 ? 'badge-green' : pct !== null && pct >= 75 ? 'badge-amber' : 'badge-red'
    return <span className={`badge ${cls}`} title={b.title}>{b.text}</span>
  }

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 20 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>Rep Incentive Report</h1>
          <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0' }}>
            {period} · {filtered.length}{filterActive ? ` of ${reps.length}` : ''} reps · Total: <strong style={{ color: 'var(--accent)' }}>{fmt(repTile('total_payout'))}</strong>
            {' '}<DrillTileLinks drills={repDrill.dl('total_payout', 'the people behind this payout')}
              open={repDrill.open} onToggle={repDrill.toggle} />
          </p>
        </div>
        {/* WYSIWYG (§3c): every format renders from buildPayload() — the FILTERED rows on the list tabs,
            the SELECTED rep alone on Individual Rep. Send takes `exportPayload` (in-browser render →
            /notify/send-file), NOT the old server report-key path (reportKey "commissions", period
            only) which re-queried the whole org and emailed every rep's pay. */}
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          {/* Itemized per-rep statement PDF (server-rendered). Individual tab → the selected rep alone;
              team tabs → every rep currently shown, in one multi-page PDF. Additional to the exports at
              right, not a replacement for the proven WYSIWYG table export. */}
          {tab === 'individual' ? (
            <button className="btn btn-secondary" onClick={downloadStatement} disabled={!currentRep}
              title="Download this rep's itemized incentive statement (line-by-line, PDF)">
              📄 Incentive Statement
            </button>
          ) : tab === 'range' ? null : (
            <button className="btn btn-secondary" onClick={downloadAllStatements} disabled={!filtered.length}
              title="Download an itemized incentive statement for every rep currently shown — one PDF">
              📄 All Statements (PDF)
            </button>
          )}
          <button className="btn btn-secondary" onClick={downloadCSV}>📥 CSV</button>
          <ExportButtons payload={buildPayload} compact />
          <SendReportButton exportPayload={buildPayload} title={exportTitle} compact />
        </div>
      </div>
      {/* WHAT THE LANDING HOOK DID FOR THIS MONTH (index §6l): "Auto-calculated at … from the upload of …", or
          "Auto-calculation refused: …" — the backend's one sentence from GET /calc-status → auto_calc. When a
          queued run finishes, the rows below re-read on their own. */}
      <AutoCalcNotice period={period} onSettled={() => {
        api(`/api/v1/commcalc/commissions/${encodeURIComponent(period)}?org_id=${ORG_ID}`)
          .then(setReps).catch(console.error)
      }} />
      {tab === 'individual' && (
        <div style={{ fontSize: 12, color: 'var(--text2)', margin: '-10px 0 14px' }}>
          🔒 Exports on this tab contain <b>only {currentRep ? repLabel(currentRep) : 'the selected rep'}</b>.
          {' '}Switch to Rep Breakdown to export the whole filtered team.
        </div>
      )}

      {/* RULE FIVE (§3d) standard bar — ABOVE the tabs so the active filter (which drives the always-visible
          header total AND both the Breakdown and Compensation tables) is always visible + clearable, on any tab. */}
      <StandardFilterBar value={filt} onChange={setFilt} show={{ period: false }}
        storeOptions={opts.stores} marketOptions={opts.markets} repOptions={opts.reps}
        repLabel="Reps…" sortFields={sortFieldsForTab}
        right={<>
          {/* THE RANGE'S OWN WINDOW LIVES IN THE SHARED BAR (owner 2026-10-31: *"it should be next to
              the filters"*). From-month / to-month ARE this tab's filters, so they belong beside the
              core set and the Sort by control rather than in a row of their own below the tabs. The
              bar's `right` slot is the documented place for a module-specific control (§3d) — the core
              set is appended to, never substituted. */}
          {tab === 'range' && rangeWindowControls}
          <span style={{ fontSize: 13, color: 'var(--text2)', alignSelf: 'center' }}>{filtered.length} of {reps.length} rows</span>
        </>} />

      {/* Tabs */}
      <div style={{ display: 'flex', gap: 4, marginBottom: 20, background: 'var(--surface2)', padding: 4, borderRadius: 10, width: 'fit-content' }}>
        {TABS.map(t => (
          <button key={t.id} onClick={() => setTab(t.id)} className="btn" style={{
            background: tab === t.id ? 'var(--c-bg-ffffff)' : 'transparent',
            color: tab === t.id ? 'var(--accent)' : 'var(--text2)',
            boxShadow: tab === t.id ? '0 1px 3px rgba(0,0,0,0.1)' : 'none',
            fontSize: 13,
          }}>
            {t.label}
          </button>
        ))}
      </div>

      {/* Rep Breakdown */}
      {tab === 'breakdown' && (
        <div>
          <div className="table-wrapper">
            <table>
              <thead>
                {/* A SORTABLE HEADER IS THE SAME SORT AS THE BAR'S (§CORE-28) — `onSort` toggles
                    `filt.sort`, which is what the dropdown above shows and what orders `filtered`.
                    Columns the report has not declared sortable stay plain <th>. */}
                <tr>
                  <SortableTh field="rep" sort={sortState} onSort={onSort}>Rep</SortableTh>
                  <SortableTh field="store" sort={sortState} onSort={onSort}>Store</SortableTh>
                  <SortableTh field="tier" sort={sortState} onSort={onSort}>Tier</SortableTh>
                  <SortableTh field="kpis_met" sort={sortState} onSort={onSort}>KPIs</SortableTh>
                  <th>PA</th><th>BA</th><th>UA</th>
                  <th style={{ textAlign: 'right' }}>ACC GP</th>
                  <th style={{ textAlign: 'right' }}>ACIMA</th>
                  {hasInstallment && <th style={{ textAlign: 'right' }} title="Multi-month / Total-carrier installment pay (already inside Payout)">Installment</th>}
                  <SortableTh field="subtotal" sort={sortState} onSort={onSort} style={{ textAlign: 'right' }}>Subtotal</SortableTh>
                  <SortableTh field="total_payout" sort={sortState} onSort={onSort} style={{ textAlign: 'right' }}>Payout</SortableTh>
                  {hasGoogle && <th title="Google rating vs target, per store this rep works at — display only, not part of pay">Google</th>}
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr><td colSpan={(hasInstallment ? 12 : 11) + (hasGoogle ? 1 : 0)} style={{ textAlign: 'center', padding: 40 }}>
                    <div className="spinner" style={{ margin: '0 auto' }} />
                  </td></tr>
                ) : filtered.length === 0 ? (
                  <tr><td colSpan={(hasInstallment ? 12 : 11) + (hasGoogle ? 1 : 0)} style={{ textAlign: 'center', color: 'var(--text3)', padding: 40 }}>
                    No data. Upload files and run calculation.
                  </td></tr>
                ) : filtered.map((r, i) => (
                  <tr key={i}>
                    <td>
                      <button
                        style={{ background: 'none', border: 'none', cursor: 'pointer', fontWeight: 500,
                          color: 'var(--accent)', textDecoration: 'underline', fontSize: 13, padding: 0 }}
                        onClick={() => { setSelectedRep(r.epay_salesperson); setTab('individual') }}
                      >
                        {r.storeops_name || r.epay_salesperson}
                      </button>
                      {' '}
                      {explainOpen && <a href={`${EXPLAIN_PAGE}?rep=${encodeURIComponent(r.storeops_name || r.epay_salesperson)}`}
                        title={`How was this incentive calculated? (plan${multimonthOffered(mmStatus) ? ' + multi-month' : ''} drill-down)`}
                        style={{ fontSize: 11, textDecoration: 'none' }}>🔬</a>}
                    </td>
                    <td style={{ color: 'var(--text3)', fontSize: 12 }}>{r.store?.substring(0, 25)}</td>
                    <td><TierBadge r={r} /></td>
                    <td style={{ fontSize: 12 }}>{r.kpis_met}/{r.total_kpis}</td>
                    <td>{r.premium_acts}</td>
                    <td>{r.byod_acts}</td>
                    <td>{r.upgrade_acts}</td>
                    <td style={{ textAlign: 'right' }}>{fmt(r.acc_comm)}</td>
                    <td style={{ textAlign: 'right', color: r.acima_comm > 0 ? 'var(--c-fg-7c3aed)' : 'var(--text3)' }}>
                      {r.acima_comm > 0 ? fmt(r.acima_comm) : '—'}
                    </td>
                    {hasInstallment && <td style={{ textAlign: 'right', color: instOf(r) ? 'var(--c-fg-0369a1)' : 'var(--text3)' }}>{instOf(r) ? fmt(instOf(r)) : '—'}</td>}
                    <td style={{ textAlign: 'right' }}>{fmt(r.subtotal)}</td>
                    <td style={{ textAlign: 'right', fontWeight: 700, color: 'var(--accent)' }}>{fmt(r.total_payout)}</td>
                    {hasGoogle && <td><GoogleRatingChips list={googleFor(r.storeops_name || r.epay_salesperson)} compact /></td>}
                  </tr>
                ))}
              </tbody>
              {filtered.length > 0 && (
                <tfoot>
                  <tr style={{ background: 'var(--surface2)', fontWeight: 700 }}>
                    <td colSpan={9} style={{ textAlign: 'right', paddingRight: 8, color: 'var(--text2)' }}>Total:</td>
                    {/* NO LINK ON THIS ONE (§CORE-17.3k): it adds two columns at the TOTAL, and
                        one of them is not a column the one home sums at all. */}
                    {hasInstallment && <td style={{ textAlign: 'right', color: 'var(--c-fg-0369a1)' }}>{fmt(filtered.reduce((s, r) => s + instOf(r), 0))}</td>}
                    <td style={{ textAlign: 'right', color: 'var(--text2)' }}>{fmt(repTile('subtotal'))}</td>
                    <td style={{ textAlign: 'right', color: 'var(--accent)' }}>
                      {fmt(repTile('total_payout'))}
                    </td>
                    {hasGoogle && <td />}
                  </tr>
                </tfoot>
              )}
            </table>
          </div>
          {/* ONE renderer for whichever figure is open — the people that figure was folded from,
              each naming the stored month it was read out of. */}
          {repDrill.panel && <DrillDownPanel panel={repDrill.panel} extraColumns={REP_DRILL_COLUMNS} />}
          <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 8 }}>
            <DrillTileLinks drills={repDrill.dl('subtotal', 'the subtotal rows',
                                                'premium_acts', 'the premium activations',
                                                'byod_acts', 'the BYOD activations',
                                                'upgrade_acts', 'the upgrades')}
              open={repDrill.open} onToggle={repDrill.toggle} />
          </div>
        </div>
      )}

      {/* Individual Rep */}
      {tab === 'individual' && (
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 20 }}>
            <select className="select" value={selectedRep} onChange={e => setSelectedRep(e.target.value)}>
              <option value="">Select rep...</option>
              {repList.map(r => <option key={r} value={r}>{r}</option>)}
            </select>
            {currentRep && explainOpen && (
              <a className="btn btn-secondary" style={{ textDecoration: 'none' }}
                href={`${EXPLAIN_PAGE}?rep=${encodeURIComponent(currentRep.storeops_name || currentRep.epay_salesperson)}`}
                title={multimonthOffered(mmStatus) ? 'Plan + multi-month drill-down: which assignment, per-rule lines, installment gates & MA cross-reference' : 'Plan drill-down: which assignment and the per-rule lines'}>
                🔬 How was this calculated?
              </a>
            )}
            {/* This rep's itemized statement — co-located with the rep selector so it is reliably visible
                on the Individual Rep tab (there is also a copy in the top export bar). */}
            {currentRep && (
              <button className="btn btn-secondary" onClick={downloadStatement}
                title="Download this rep's itemized incentive statement (line-by-line, PDF)">
                📄 Incentive Statement (PDF)
              </button>
            )}
            {currentRep && (
              <SendReportButton title={`Incentive statement — ${repLabel(currentRep)} — ${period}`}
                label="📤 Send statement" serverFiles={currentRepStatementFiles} />
            )}
            {/* This rep's Google store rating(s) — chips sit beside the person, exactly like on the
                ranking/review scorecards. Renders nothing when there is no rating data. */}
            <GoogleRatingChips list={googleFor(currentRepName)} />
          </div>

          {currentRep ? (
            <div>
              {/* Summary cards */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 16, marginBottom: 20 }}>
                <div className="card" style={{ textAlign: 'center' }}>
                  <div style={{ fontSize: 28, fontWeight: 700, color: 'var(--accent)' }}>{fmt(currentRep.total_payout)}</div>
                  <div style={{ color: 'var(--text2)', fontSize: 12 }}>Total Payout</div>
                </div>
                <div className="card" style={{ textAlign: 'center' }}>
                  <div style={{ fontSize: 28, fontWeight: 700 }}>{fmt(currentRep.subtotal)}</div>
                  <div style={{ color: 'var(--text2)', fontSize: 12 }}>Subtotal (pre-tier)</div>
                </div>
                {isBoost ? (
                  <div className="card" style={{ textAlign: 'center' }}>
                    <div style={{ fontSize: 28, fontWeight: 700 }}>
                      <span style={{ color: currentRep.tier >= 1 ? 'var(--c-fg-16a34a)' : currentRep.tier >= 0.75 ? 'var(--c-fg-d97706)' : 'var(--c-fg-dc2626)' }}>
                        {kpiTierPct(currentRep) !== null ? `${kpiTierPct(currentRep)}%` : '—'}
                      </span>
                    </div>
                    <div style={{ color: 'var(--text2)', fontSize: 12 }}>Tier Multiplier · {currentRep.kpis_met}/{currentRep.total_kpis} KPIs</div>
                  </div>
                ) : (
                  <div className="card" style={{ textAlign: 'center' }}>
                    <div style={{ fontSize: 16, fontWeight: 700, marginTop: 6 }}>{currentRep.plan_name || '— no plan —'}</div>
                    <div style={{ color: 'var(--text2)', fontSize: 12 }}>Incentive Plan</div>
                  </div>
                )}
              </div>

              {/* Non-Boost carriers: pay comes from the assigned Commission Plan, not Boost line items */}
              {!isBoost && (
                <div className="card" style={{ padding: 16, marginBottom: 16 }}>
                  <div style={{ fontWeight: 600, marginBottom: 10 }}>Plan‑based Payout</div>
                  <table>
                    <tbody>
                      <tr><td>Incentive Plan</td><td style={{ textAlign: 'right', fontWeight: 600 }}>{currentRep.plan_name || '— none assigned —'}</td></tr>
                      {/* Clickable: same affordance as the Boost line items (🔍 + rs-clickable + pointer).
                          Amounts shown are UNCHANGED — the click only opens a read-only breakdown. */}
                      <tr className="rs-clickable" style={drillStyle} onClick={() => openPlanDrill('plan')}
                        title="Show the per-rule sale lines this Incentive Plan paid on">
                        <td>🔍 Plan incentive</td>
                        <td style={{ textAlign: 'right', fontWeight: 600 }}>{fmt(currentRep.plan_comm ?? 0)}</td>
                      </tr>
                      {/* SALE-TRIGGERED installments — the component the drill modal itemizes, so this is
                          the row that opens it. Rendered even at $0 (unless the residual engine is the only
                          payer) so there is ALWAYS a click path — a $0 here is exactly the case an operator
                          needs explained (every month held / no schedule / not calculated yet). */}
                      {showSaleRow && (
                        <tr className="rs-clickable" style={drillStyle} onClick={() => openPlanDrill('multimonth')}
                          title="Sale-triggered installment ledger — each device's M1–M6 with gate status and hold reason">
                          <td>🔍 Multi‑month installments{showResidRow ? ' (sale‑triggered)' : ''}</td>
                          <td style={{ textAlign: 'right', fontWeight: 600 }}>{fmt(instSale)}</td>
                        </tr>
                      )}
                      {/* RESIDUAL (raw_mi) installments — a different engine, paid off carrier residual rows
                          rather than sale lines, so the sale-triggered modal cannot itemize it. It gets its
                          own labelled row instead of being displayed under that modal's story. */}
                      {showResidRow && (
                        <tr title={`Paid by the residual engine (${sourceLabel('raw_mi')}) — per-device detail is on the full explain page`}>
                          <td>Multi‑month installments (residual · {sourceLabel('raw_mi')})</td>
                          <td style={{ textAlign: 'right', fontWeight: 600 }}>{fmt(instResid)}</td>
                        </tr>
                      )}
                      <tr style={{ fontWeight: 700 }}><td>Total Payout</td><td style={{ textAlign: 'right', color: 'var(--accent)' }}>{fmt(currentRep.total_payout)}</td></tr>
                    </tbody>
                  </table>
                  {/* multi-month money on the rows while the org has no multi-month configured: shown, and SAID */}
                  {mmStatus.state === 'off_with_money' && mmStatus.note && (instSale !== 0 || instResid !== 0) && (
                    <div style={{ fontSize: 12, color: 'var(--c-fg-b45309)', marginTop: 8 }}>⚠ {mmStatus.note}</div>
                  )}
                  {showResidRow && (
                    <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 8 }}>
                      Residual (raw‑mi) installments are paid off carrier residual rows, not off sale lines, so
                      the sale‑triggered breakdown can’t itemize them
                      {explainOpen ? <>{' — '}
                      <a href={`${EXPLAIN_PAGE}?rep=${encodeURIComponent(drillRep)}`} style={{ color: 'var(--accent)' }}>
                        open the full explain page
                      </a>{' '}for their per‑device detail.</> : '.'}
                    </div>
                  )}
                  {!currentRep.plan_name && (
                    <div style={{ marginTop: 8 }}>
                      {/* Self-diagnosing no-plan panel (attach-plan dropdown + one-click link). `explainPc`
                          is only populated once a plan drill has been opened for this rep, so the diagnosis
                          is passed when available and the panel degrades to the attach-plan dropdown when
                          not (undefined diagnosis → dropdown branch). */}
                      <NoPlanDiagnosis diagnosis={explainPc?.diagnosis} plans={plans}
                        assigning={assigning} linking={linking}
                        onAttach={attachPlan} onLink={linkAlias} />
                      <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 6 }}>
                        Or manage assignments on{' '}
                        <a href="/commcalc/commission-plans" style={{ color: 'var(--accent)' }}>Incentive Plans</a>.
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* Line items table (Boost KPI‑tier breakdown) */}
              {isBoost && (
              <div className="card" style={{ padding: 0 }}>
                <table>
                  <thead>
                    <tr>
                      <th>Item</th>
                      <th style={{ textAlign: 'right' }}>Count</th>
                      <th style={{ textAlign: 'right' }}>Rate</th>
                      <th style={{ textAlign: 'right' }}>Incentive</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr className="rs-clickable" style={drillStyle} onClick={() => openDrill('premium')}>
                      <td>🔍 Premium Activations</td>
                      <td style={{ textAlign: 'right' }}>{currentRep.premium_acts}</td>
                      <td style={{ textAlign: 'right', color: 'var(--text3)', fontSize: 12 }}>{fmt(cfg.premium_flat || 0)}/act</td>
                      <td style={{ textAlign: 'right', fontWeight: 600 }}>{fmt(currentRep.premium_comm)}</td>
                    </tr>
                    <tr className="rs-clickable" style={drillStyle} onClick={() => openDrill('byod')}>
                      <td>🔍 BYOD Activations</td>
                      <td style={{ textAlign: 'right' }}>{currentRep.byod_acts}</td>
                      <td style={{ textAlign: 'right', color: 'var(--text3)', fontSize: 12 }}>{fmt((cfg.byod_flat || 0) + (cfg.byod_extra_spiff || 0))}/act</td>
                      <td style={{ textAlign: 'right', fontWeight: 600 }}>{fmt(currentRep.byod_comm)}</td>
                    </tr>
                    <tr className="rs-clickable" style={drillStyle} onClick={() => openDrill('upgrade')}>
                      <td>🔍 Device Upgrades</td>
                      <td style={{ textAlign: 'right' }}>{currentRep.upgrade_acts}</td>
                      <td style={{ textAlign: 'right', color: 'var(--text3)', fontSize: 12 }}>{fmt(cfg.upgrade_flat || 0)}/act</td>
                      <td style={{ textAlign: 'right', fontWeight: 600 }}>{fmt(currentRep.upgrade_comm)}</td>
                    </tr>
                    <tr className="rs-clickable" style={drillStyle} onClick={() => openDrill('accessories')}>
                      <td>🔍 Accessories (10% GP)</td>
                      <td style={{ textAlign: 'right', color: 'var(--text3)', fontSize: 12 }}>GP</td>
                      <td style={{ textAlign: 'right', color: 'var(--text3)', fontSize: 12 }}>10% GP</td>
                      <td style={{ textAlign: 'right', fontWeight: 600 }}>{fmt(currentRep.acc_comm)}</td>
                    </tr>
                    <tr className="rs-clickable" style={drillStyle} onClick={() => openDrill('setup')}>
                      <td>🔍 Setup Fees (10% GP)</td>
                      <td style={{ textAlign: 'right', color: 'var(--text3)', fontSize: 12 }}>GP</td>
                      <td style={{ textAlign: 'right', color: 'var(--text3)', fontSize: 12 }}>10% GP</td>
                      <td style={{ textAlign: 'right', fontWeight: 600 }}>{fmt(currentRep.setup_fee_comm)}</td>
                    </tr>
                    <tr>
                      <td>Trade-In SPIFF</td>
                      <td style={{ textAlign: 'right', color: 'var(--text3)', fontSize: 12 }}>—</td>
                      <td style={{ textAlign: 'right', color: 'var(--text3)', fontSize: 12 }}>{fmt(cfg.trade_in_spiff || 0)}/trade</td>
                      <td style={{ textAlign: 'right', fontWeight: 600 }}>{fmt(currentRep.trade_in_comm)}</td>
                    </tr>
                    {(currentRep.acima_comm || 0) > 0 && (
                      <tr className="rs-clickable" style={drillStyle} onClick={() => openDrill('acima')}>
                        <td>🔍 ACIMA Lease SPIFF</td>
                        <td style={{ textAlign: 'right', color: 'var(--text3)', fontSize: 12 }}>
                          {Math.round((currentRep.acima_comm || 0) / (cfg.acima_spiff || 25))} txns
                        </td>
                        <td style={{ textAlign: 'right', color: 'var(--text3)', fontSize: 12 }}>{fmt(cfg.acima_spiff || 25)} each</td>
                        <td style={{ textAlign: 'right', fontWeight: 600, color: 'var(--c-fg-7c3aed)' }}>{fmt(currentRep.acima_comm)}</td>
                      </tr>
                    )}
                    <tr style={{ background: 'var(--surface2)', fontWeight: 700 }}>
                      <td colSpan={3}>Subtotal</td>
                      <td style={{ textAlign: 'right' }}>{fmt(currentRep.subtotal)}</td>
                    </tr>
                    <tr style={{ fontWeight: 700 }}>
                      <td colSpan={3}>× {tierBadge(tierByRep[String(currentRep.epay_salesperson || '').trim().toUpperCase()], currentRep).text} Tier</td>
                      <td style={{ textAlign: 'right', color: 'var(--accent)' }}>{fmt(currentRep.total_payout)}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              )}

              {/* Chargeback review */}
              {(() => {
                const repCbs = chargebacks.filter(cb => cb.epay_salesperson === currentRep.epay_salesperson)
                if (!repCbs.length) return null
                const deducted = repCbs.filter(c => c.deduct).reduce((s, c) => s + (c.amount || 0), 0)
                return (
                  <div className="card" style={{ padding: 0, marginTop: 20, border: '1px solid var(--c-bg-fca5a5)' }}>
                    <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--border)', fontWeight: 600, background: 'var(--c-bg-fef2f2)', color: 'var(--c-fg-991b1b)' }}>
                      ⚠️ Potential Chargebacks — {repCbs.length} items · Toggle to deduct from payout
                    </div>
                    <table>
                      <thead>
                        <tr>
                          <th style={{ textAlign: 'left' }}>Source</th>
                          <th style={{ textAlign: 'left' }}>Description</th>
                          <th style={{ textAlign: 'left' }}>MDN/IMEI</th>
                          <th style={{ textAlign: 'right' }}>Amount</th>
                          <th style={{ textAlign: 'center' }}>Deduct?</th>
                        </tr>
                      </thead>
                      <tbody>
                        {repCbs.map(cb => (
                          <tr key={cb.id} style={{ background: cb.deduct ? 'var(--c-bg-fef2f2)' : undefined }}>
                            <td style={{ fontSize: 11, textTransform: 'uppercase', color: 'var(--text3)' }}>{cb.source}</td>
                            <td style={{ fontSize: 12 }}>{cb.description}</td>
                            <td style={{ fontSize: 11, color: 'var(--text3)' }}>{cb.mdn || cb.imei || '—'}</td>
                            <td style={{ textAlign: 'right', fontWeight: 600 }}>{fmt(cb.amount)}</td>
                            <td style={{ textAlign: 'center' }}>
                              <input type="checkbox" checked={!!cb.deduct}
                                onChange={e => toggleChargeback(cb.id, e.target.checked)}
                                style={{ width: 18, height: 18, cursor: 'pointer' }} />
                            </td>
                          </tr>
                        ))}
                        <tr style={{ fontWeight: 700, background: 'var(--surface2)' }}>
                          <td colSpan={3}>Total Deducted</td>
                          <td style={{ textAlign: 'right', color: 'var(--red)' }}>−{fmt(deducted)}</td>
                          <td></td>
                        </tr>
                        <tr style={{ fontWeight: 700 }}>
                          <td colSpan={3}>Final Payout (after all deductions)</td>
                          <td style={{ textAlign: 'right', color: 'var(--accent)' }}>{fmt((currentRep.total_payout || 0) - deducted - (currentRep.ops_chargeback_deduction || 0))}</td>
                          <td></td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                )
              })()}

              {/* Ops-accountability chargebacks (POSTED, read-only) — retail-ops' commcalc.ops_chargeback,
                  commission-applied. Deducted from this person's commission for the period. Posting/waiving
                  happens on the DM Verify page (retail-ops), NOT here — this is a read-only statement line. */}
              {(() => {
                const lines = currentRep.ops_chargeback_lines || []
                if (!lines.length) return null
                const opsTotal = currentRep.ops_chargeback_deduction ?? lines.reduce((s, l) => s + (l.amount || 0), 0)
                const hasCbItems = chargebacks.some(cb => cb.epay_salesperson === currentRep.epay_salesperson)
                return (
                  <div className="card" style={{ padding: 0, marginTop: 20, border: '1px solid var(--c-bg-fca5a5)' }}>
                    <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--border)', fontWeight: 600, background: 'var(--c-bg-fef2f2)', color: 'var(--c-fg-991b1b)' }}>
                      🔻 Ops Accountability Chargebacks — {lines.length} POSTED · deducted from incentive
                    </div>
                    <table>
                      <thead>
                        <tr>
                          <th style={{ textAlign: 'left' }}>Ops chargeback</th>
                          <th style={{ textAlign: 'center' }}>Status</th>
                          <th style={{ textAlign: 'right' }}>Amount</th>
                        </tr>
                      </thead>
                      <tbody>
                        {lines.map((l, i) => (
                          <tr key={i}>
                            <td style={{ fontSize: 12 }}>{l.label}</td>
                            <td style={{ textAlign: 'center' }}>
                              <span className="badge badge-red" style={{ textTransform: 'uppercase', fontSize: 10 }}>{l.status || 'posted'}</span>
                            </td>
                            <td style={{ textAlign: 'right', fontWeight: 600 }}>−{fmt(l.amount)}</td>
                          </tr>
                        ))}
                        <tr style={{ fontWeight: 700, background: 'var(--surface2)' }}>
                          <td colSpan={2}>Total ops chargebacks deducted</td>
                          <td style={{ textAlign: 'right', color: 'var(--red)' }}>−{fmt(opsTotal)}</td>
                        </tr>
                        {!hasCbItems && (
                          <tr style={{ fontWeight: 700 }}>
                            <td colSpan={2}>Final Payout (after ops chargebacks)</td>
                            <td style={{ textAlign: 'right', color: 'var(--accent)' }}>{fmt(currentRep.final_payout ?? ((currentRep.total_payout || 0) - opsTotal))}</td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                    <div style={{ padding: '8px 16px', fontSize: 11, color: 'var(--text3)' }}>
                      Posted or waived by management on the DM Verify page — read-only here.
                    </div>
                  </div>
                )
              })()}

              {/* GOOGLE STORE RATINGS for this rep — the fuller per-store view (rating vs target, review
                  count, any open action plan) with Google's recent reviews collapsed behind a toggle.
                  Sits BELOW the pay statement on purpose: it is context, not compensation, and it changes
                  no number above it. Renders nothing at all when the tenant has no Google data. */}
              <div style={{ marginTop: 20 }}>
                <GoogleRatingDetail repName={currentRepName}
                  title={`Google store ratings — ${currentRep.storeops_name || currentRep.epay_salesperson}`} />
              </div>
            </div>
          ) : (
            <div style={{ textAlign: 'center', padding: 60, color: 'var(--text3)' }}>
              Select a rep to view their incentive breakdown
            </div>
          )}
        </div>
      )}

      {/* Compensation by Line */}
      {tab === 'compensation' && (
        <div className="table-wrapper">
          <table>
            <thead>
              <tr>
                <th>Rep</th>
                <th style={{ textAlign: 'right' }}>Premium</th>
                <th style={{ textAlign: 'right' }}>BYOD</th>
                <th style={{ textAlign: 'right' }}>Upgrades</th>
                <th style={{ textAlign: 'right' }}>Accessories</th>
                <th style={{ textAlign: 'right' }}>Setup Fees</th>
                <th style={{ textAlign: 'right' }}>Trade-Ins</th>
                <th style={{ textAlign: 'right' }}>ACIMA</th>
                <th style={{ textAlign: 'right' }}>Subtotal</th>
                <th style={{ textAlign: 'right' }}>Payout</th>
                {hasGoogle && <th title="Google rating vs target, per store this rep works at — display only, not part of pay">Google</th>}
              </tr>
            </thead>
            <tbody>
              {filtered.map((r, i) => (
                <tr key={i}>
                  <td style={{ fontWeight: 500 }}>{r.storeops_name || r.epay_salesperson}</td>
                  <td style={{ textAlign: 'right' }} title={sliceReason(r) || undefined}>{slice(r, r.premium_comm, fmt)}</td>
                  <td style={{ textAlign: 'right' }} title={sliceReason(r) || undefined}>{slice(r, r.byod_comm, fmt)}</td>
                  <td style={{ textAlign: 'right' }} title={sliceReason(r) || undefined}>{slice(r, r.upgrade_comm, fmt)}</td>
                  <td style={{ textAlign: 'right' }} title={sliceReason(r) || undefined}>{slice(r, r.acc_comm, fmt)}</td>
                  <td style={{ textAlign: 'right' }} title={sliceReason(r) || undefined}>{slice(r, r.setup_fee_comm, fmt)}</td>
                  <td style={{ textAlign: 'right' }} title={sliceReason(r) || undefined}>{slice(r, r.trade_in_comm, fmt)}</td>
                  <td style={{ textAlign: 'right', color: r.acima_comm > 0 ? 'var(--c-fg-7c3aed)' : 'var(--text3)' }}
                      title={sliceReason(r) || undefined}>
                    {r.acima_comm > 0 ? fmt(r.acima_comm) : '—'}
                  </td>
                  <td style={{ textAlign: 'right' }} title={sliceReason(r) || undefined}>{slice(r, r.subtotal, fmt)}</td>
                  <td style={{ textAlign: 'right', fontWeight: 700, color: 'var(--accent)' }}>{fmt(r.total_payout)}</td>
                  {hasGoogle && <td><GoogleRatingChips list={googleFor(r.storeops_name || r.epay_salesperson)} compact /></td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* MONTH RANGE (owner 2026-09-25) — every month in [from, to] on one page, one row per rep per
          month, a subtotal per month and a grand total. Each month's rows ARE that month's single-month
          report (the backend loops get_commissions over account/_period.month_range); nothing here
          recomputes pay. The standard filter bar applies exactly as on the other tabs. */}
      {tab === 'range' && (
        <div>
          <div style={{ display: 'flex', gap: 10, alignItems: 'flex-end', flexWrap: 'wrap', marginBottom: 14 }}>
            <label style={{ fontSize: 12 }}>
              <div style={{ color: 'var(--text3)', marginBottom: 2 }}>One employee over these months</div>
              <select className="input" value={rangeRepPick} onChange={e => setRangeRep(e.target.value)}>
                {rangeRepOptions.map(n => <option key={n} value={n}>{n}</option>)}
              </select>
            </label>
            <button className="btn" disabled={!rangeRepPick || !rangeSpan || rangeSpan > RANGE_MAX_MONTHS}
              onClick={() => downloadRangeStatement('pdf')}>📄 Statement PDF</button>
            <button className="btn" disabled={!rangeRepPick || !rangeSpan || rangeSpan > RANGE_MAX_MONTHS}
              onClick={() => downloadRangeStatement('csv')}>⬇ CSV</button>
            <span style={{ fontSize: 12, color: 'var(--text3)' }}>
              a section per month with its total, then the total for the range
            </span>
          </div>
          {rangeErr && <div style={{ color: 'var(--c-fg-b91c1c)', fontSize: 13, marginBottom: 10 }}>{rangeErr}</div>}
          {/* WHICH MONTHS ARE SHORT A BREAKDOWN, NAMED ONCE (§COMMCALC-09). A range is where this
              mattered most: summing a month whose breakdown was never computed beside one that was
              printed a Subtotal total that was quietly short. The server no longer adds those in, and
              this says which months to recalculate. The months come from the server's own verdict on
              each row — the test is not re-derived here. */}
          {notRecordedMonths.length > 0 && (
            <div style={{ fontSize: 12, color: 'var(--c-fg-b45309)', marginBottom: 10, maxWidth: 760 }}>
              Subtotal is blank for {notRecordedMonths.join(', ')} — those months were last calculated
              before the pay breakdown existed, so only the total was stored. Each month&apos;s Payout
              is correct and is still included. Run Calculation for those months to fill the breakdown
              in; it does not change anyone&apos;s total.
            </div>
          )}
          {rangeData && (
            <div className="table-wrapper">
              <table>
                <thead>
                  {/* Month is NOT sortable: it is the section key — the sort orders the rows inside
                      each month. Same `filt.sort` as the bar's dropdown. */}
                  <tr>
                    <th>Month</th>
                    <SortableTh field="rep" sort={sortState} onSort={onSort}>Rep</SortableTh>
                    <SortableTh field="store" sort={sortState} onSort={onSort}>Store</SortableTh>
                    <th style={{ textAlign: 'right' }}>PA</th><th style={{ textAlign: 'right' }}>BA</th><th style={{ textAlign: 'right' }}>UA</th>
                    <th style={{ textAlign: 'right' }}>Subtotal</th>
                    <SortableTh field="total_payout" sort={sortState} onSort={onSort} style={{ textAlign: 'right' }}>Payout</SortableTh>
                    <SortableTh field="final_payout" sort={sortState} onSort={onSort} style={{ textAlign: 'right' }} title="Payout less chargeback and ops-chargeback deductions">Final</SortableTh>
                  </tr>
                </thead>
                <tbody>
                  {rangeView.blocks.map(b => (
                    <Fragment key={b.month}>
                      {b.rows.length === 0 ? (
                        <tr><td style={{ fontWeight: 600 }}>{b.month}</td>
                          <td colSpan={8} style={{ color: 'var(--text3)' }}>No incentive rows for this month{filterActive ? ' under the current filter' : ''}.</td></tr>
                      ) : b.rows.map((r, i) => (
                        <tr key={`${b.month}:${i}`}>
                          <td style={{ fontWeight: i === 0 ? 600 : 400, color: i === 0 ? undefined : 'var(--text3)' }}>{i === 0 ? b.month : ''}</td>
                          <td>{r.storeops_name || r.epay_salesperson}</td>
                          <td style={{ color: 'var(--text3)', fontSize: 12 }}>{String(r.store || '').substring(0, 25)}</td>
                          <td style={{ textAlign: 'right' }}>{r.premium_acts ?? 0}</td>
                          <td style={{ textAlign: 'right' }}>{r.byod_acts ?? 0}</td>
                          <td style={{ textAlign: 'right' }}>{r.upgrade_acts ?? 0}</td>
                          <td style={{ textAlign: 'right' }} title={sliceReason(r) || undefined}>{slice(r, r.subtotal, fmt)}</td>
                          <td style={{ textAlign: 'right', fontWeight: 700, color: 'var(--accent)' }}>{fmt(r.total_payout)}</td>
                          <td style={{ textAlign: 'right' }}>{fmt(r.final_payout ?? r.total_payout)}</td>
                        </tr>
                      ))}
                      {b.rows.length > 0 && (
                        <tr style={{ background: 'var(--surface2)', fontWeight: 600 }}>
                          <td colSpan={3} style={{ textAlign: 'right', color: 'var(--text2)' }}>{b.month} · {b.totals.reps} rep{b.totals.reps === 1 ? '' : 's'}</td>
                          <td style={{ textAlign: 'right' }}>{b.totals.premium_acts}</td>
                          <td style={{ textAlign: 'right' }}>{b.totals.byod_acts}</td>
                          <td style={{ textAlign: 'right' }}>{b.totals.upgrade_acts}</td>
                          <td style={{ textAlign: 'right' }}>{fmt(b.totals.subtotal)}</td>
                          <td style={{ textAlign: 'right', color: 'var(--accent)' }}>{fmt(b.totals.total_payout)}</td>
                          <td style={{ textAlign: 'right' }}>{fmt(b.totals.final_payout)}</td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </tbody>
                <tfoot>
                  <tr style={{ background: 'var(--surface2)', fontWeight: 700, borderTop: '2px solid var(--border)' }}>
                    <td colSpan={3} style={{ textAlign: 'right' }}>
                      Total · {rangeData.months.length} month{rangeData.months.length === 1 ? '' : 's'}
                    </td>
                    <td style={{ textAlign: 'right' }}>{rangeView.grand.premium_acts}</td>
                    <td style={{ textAlign: 'right' }}>{rangeView.grand.byod_acts}</td>
                    <td style={{ textAlign: 'right' }}>{rangeView.grand.upgrade_acts}</td>
                    <td style={{ textAlign: 'right' }}>{fmt(rangeView.grand.subtotal)}</td>
                    <td style={{ textAlign: 'right', color: 'var(--accent)' }}>{fmt(rangeView.grand.total_payout)}</td>
                    <td style={{ textAlign: 'right' }}>{fmt(rangeView.grand.final_payout)}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
          )}
          {!rangeData && !rangeBusy && !rangeErr && (
            <div style={{ fontSize: 13, color: 'var(--text3)' }}>Pick the months and press Show months.</div>
          )}
        </div>
      )}

      {/* Commission component drill-down — the exact transactions behind a paid-out line */}
      {drillComp && (() => {
        const b = drillOk ? drillOk[drillComp] : null   // drillOk = drillData, gated on rep+period (INFO-4)
        const moneyBucket = drillComp === 'accessories' || drillComp === 'setup'
        // Price / GP only where the SERVER served them: the percentage-paid buckets (accessories / setup — the
        // customer's price the rep is paid a % of). A count-paid bucket carries no carrier money for ANY viewer
        // (owner 2026-09-28, index §6m — backend payout_audience.rep_incentive_drill), so it has no such columns.
        const showMoneyCols = moneyBucket && !!b?.items?.some((it: any) => it?.ext_price !== undefined)
        return (
          <div onClick={() => setDrillComp(null)} style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}>
            <div onClick={e => e.stopPropagation()} style={{ background: 'var(--surface)', borderRadius: 12, padding: 20, width: 'min(900px,97vw)', maxHeight: '88vh', overflowY: 'auto', boxShadow: '0 12px 40px rgba(0,0,0,0.25)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, marginBottom: 8 }}>
                <div>
                  <div style={{ fontSize: 16, fontWeight: 700 }}>{COMP_LABEL[drillComp]} · {currentRep?.storeops_name || currentRep?.epay_salesperson}</div>
                  <div style={{ fontSize: 12, color: 'var(--text3)' }}>{period}{b ? ` · ${moneyBucket ? `${b.count} line${b.count === 1 ? '' : 's'} · ${fmt(b.sales)} sales · ${fmt(b.gp)} GP` : `${b.count} transaction${b.count === 1 ? '' : 's'}`}` : ''}{drillFresh?.source === 'daily_sales_feed' ? ' · source: daily feed' : ''}</div>
                </div>
                <button className="btn btn-secondary" style={{ padding: '2px 10px' }} onClick={() => setDrillComp(null)}>✕</button>
              </div>
              {drillBusy ? (
                <div style={{ padding: 40, textAlign: 'center', color: 'var(--text3)' }}>Loading transactions…</div>
              ) : drillFresh?.error ? (
                <div style={{ padding: 20, color: 'var(--c-fg-dc2626)', fontSize: 13 }}>❌ {drillFresh.error}</div>
              ) : !b || b.items.length === 0 ? (
                <div style={{ padding: 20, color: 'var(--text3)', fontSize: 13 }}>No transactions found for this component in {period}.</div>
              ) : (
                <div style={{ overflowX: 'auto' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                    <thead><tr style={{ background: 'var(--surface2)' }}>
                      {['Date', 'Trans ID', 'Product', drillComp === 'acima' ? 'Tender' : 'Contract', 'MDN', ...(showMoneyCols ? ['Price', 'GP'] : [])].map(h =>
                        <th key={h} style={{ textAlign: h === 'Price' || h === 'GP' ? 'right' : 'left', padding: '5px 8px', fontSize: 10, fontWeight: 600, color: 'var(--text2)', whiteSpace: 'nowrap' }}>{h}</th>)}
                    </tr></thead>
                    <tbody>
                      {b.items.map((it: any, i: number) => (
                        <tr key={i} style={{ borderTop: '1px solid var(--border)' }}>
                          <td style={{ padding: '5px 8px', whiteSpace: 'nowrap' }}>{it.date}</td>
                          <td style={{ padding: '5px 8px', fontFamily: 'monospace' }}>{it.trans_id}</td>
                          <td style={{ padding: '5px 8px' }}>{it.product || '—'}</td>
                          <td style={{ padding: '5px 8px' }}>{drillComp === 'acima' ? (it.tender_type || '—') : (it.contract_type || '—')}</td>
                          <td style={{ padding: '5px 8px' }}>{it.mdn || '—'}</td>
                          {showMoneyCols && <td style={{ padding: '5px 8px', textAlign: 'right' }}>{fmt(it.ext_price)}</td>}
                          {showMoneyCols && <td style={{ padding: '5px 8px', textAlign: 'right' }}>{fmt(it.gp)}</td>}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        )
      })()}

      {/* PLAN-MODE drill-down (non-Boost carriers) — DISPLAY ONLY: reads /commission-explain, writes
          nothing, changes no payout number. Deliberately a SEPARATE modal from the Boost one above so
          the Boost path stays byte-identical. */}
      {planDrill && (() => {
        const rep = drillRep
        const isPlanTab = planDrill === 'plan'
        const liveTotal = explainPc ? (explainPc.total_payout ?? 0) : null
        const storedPlan = explainRec ? (explainRec.plan_comm ?? 0) : null
        const drifted = storedPlan !== null && liveTotal !== null && Math.abs(storedPlan - liveTotal) >= 0.01
        const mmTotals = explainMm?.totals || {}
        return (
          <div onClick={() => setPlanDrill(null)} style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}>
            <div onClick={e => e.stopPropagation()} style={{ background: 'var(--surface)', borderRadius: 12, padding: 20, width: 'min(1000px,97vw)', maxHeight: '88vh', overflowY: 'auto', boxShadow: '0 12px 40px rgba(0,0,0,0.25)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, marginBottom: 8 }}>
                <div>
                  <div style={{ fontSize: 16, fontWeight: 700 }}>
                    {isPlanTab ? 'Plan incentive' : 'Multi‑month installments'} · {rep || '— no rep selected —'}
                  </div>
                  <div style={{ fontSize: 12, color: 'var(--text3)' }}>
                    {period}
                    {isPlanTab
                      ? (explainPc?.plan_name ? ` · plan: ${explainPc.plan_name} · ${planLineRows.length} matched line${planLineRows.length === 1 ? '' : 's'}` : '')
                      : (explainMm ? ` · ${mmTotals.paid ?? 0} paid · ${mmTotals.withheld ?? 0} held` : '')}
                  </div>
                </div>
                <button className="btn btn-secondary" style={{ padding: '2px 10px' }} onClick={() => setPlanDrill(null)}>✕</button>
              </div>

              {!rep ? (
                <div style={{ padding: 20, color: 'var(--text3)', fontSize: 13 }}>Select a rep first.</div>
              ) : explainBusy ? (
                <div style={{ padding: 40, textAlign: 'center', color: 'var(--text3)' }}>Loading breakdown…</div>
              ) : explainFresh?.error ? (
                <div style={{ padding: 20, color: 'var(--c-fg-dc2626)', fontSize: 13 }}>
                  ❌ {explainFresh.error}
                  <div style={{ marginTop: 10 }}>
                    <button className="btn btn-secondary" style={{ padding: '2px 10px' }}
                      onClick={() => openPlanDrill(planDrill)}>Retry</button>
                  </div>
                </div>
              ) : !explainOk ? (
                <div style={{ padding: 20, color: 'var(--text3)', fontSize: 13 }}>No breakdown returned for this rep.</div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  {explainOk.note && (
                    <div style={{ fontSize: 12, color: 'var(--c-fg-b45309)' }}>{explainOk.note}</div>
                  )}

                  {isPlanTab ? (
                    <>
                      {/* EXEC-MTD BASIS (audit fix #5): when this rep is paid from Executive MTD, the rules
                          preview inside explain_rep can still show a NON-ZERO "Subtotal × tier = total" that
                          CONTRADICTS the paid exec_mtd amount (an exec_mtd plan still carries the flat
                          activation + accessory rules the basis reads its rates from, and those rules match
                          sale lines). So suppress ALL the rules-plan rendering — header, line breakdown,
                          dead-rules, why-$0 — whenever `explainMtd` is present, leaving the Executive-MTD
                          table below as the single, coherent explanation that reconciles to plan_comm. */}
                      {!explainMtd && (explainPc?.plan_name ? (
                        <div style={{ fontSize: 13, color: 'var(--text2)' }}>
                          Plan <b style={{ color: 'var(--text)' }}>{explainPc.plan_name}</b>
                          {explainPc.assignment ? <> attached via the <b>{explainPc.assignment.scope}</b> assignment
                            {explainPc.assignment.scope_value ? <> = <b>“{explainPc.assignment.scope_value}”</b></> : null}</> : null}.
                          {' '}Subtotal {fmt((explainPc.base_payout || 0) + (explainPc.tiered_payout || 0))} × tier{' '}
                          {explainPc.tier_multiplier ?? 1} = <b style={{ color: 'var(--accent)' }}>{fmt(explainPc.total_payout || 0)}</b>
                          {explainPc.qualifying_units != null ? ` · ${explainPc.qualifying_units} qualifying unit(s)` : ''}
                        </div>
                      ) : (
                        // Full self-diagnosing panel: the modal HAS the live explain payload, so its
                        // `diagnosis` drives the "same person → link them" / closest-names / attach-plan
                        // dropdown branches (identical to commission-explain).
                        <NoPlanDiagnosis diagnosis={explainPc?.diagnosis} plans={plans}
                          assigning={assigning} linking={linking}
                          onAttach={attachPlan} onLink={linkAlias} />
                      ))}

                      {/* EXEC-MTD BASIS: the per-category math (New/Port/BYOD/…/Upgrade count × rate +
                          Acc.Sales × %) — how this rep's commission is actually paid. Shown only for a
                          plan whose basis is Executive MTD; rules plans keep the line breakdown below. */}
                      {explainMtd && (
                        <div style={{ marginBottom: 6 }}>
                          <div style={{ fontSize: 12.5, color: 'var(--text2)', marginBottom: 6 }}>
                            Paid from <b>Executive MTD</b> — plan <b style={{ color: 'var(--text)' }}>{explainMtd.plan_name}</b>.
                            Total <b style={{ color: 'var(--accent)' }}>{fmt(explainMtd.commission || 0)}</b>
                            {' '}(activations {fmt(explainMtd.activation_pay || 0)} + accessories {fmt(explainMtd.accessory_pay || 0)}).
                          </div>
                          <div style={{ overflowX: 'auto' }}>
                            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13, minWidth: 380 }}>
                              <thead><tr>{['Component', 'Count', 'Rate', 'Pays'].map(h =>
                                <th key={h} style={{ textAlign: 'left', padding: '4px 8px', borderBottom: '1px solid var(--border)' }}>{h}</th>)}</tr></thead>
                              <tbody>
                                {(explainMtd.categories || []).map((c: any, i: number) => (
                                  <tr key={i}>
                                    <td style={{ padding: '4px 8px' }}>{c.label}</td>
                                    <td style={{ padding: '4px 8px' }}>{c.count}</td>
                                    <td style={{ padding: '4px 8px' }}>{fmt(Number(c.rate) || 0)}</td>
                                    <td style={{ padding: '4px 8px' }}>{fmt(Number(c.pay) || 0)}</td>
                                  </tr>
                                ))}
                                <tr>
                                  <td style={{ padding: '4px 8px' }}>Accessories</td>
                                  <td style={{ padding: '4px 8px' }}>{fmt(Number(explainMtd.acc_sales) || 0)}</td>
                                  <td style={{ padding: '4px 8px' }}>{((Number(explainMtd.accessory_pct) || 0) * 100).toFixed(1)}%</td>
                                  <td style={{ padding: '4px 8px' }}>{fmt(Number(explainMtd.accessory_pay) || 0)}</td>
                                </tr>
                                <tr style={{ fontWeight: 700, borderTop: '1px solid var(--border)' }}>
                                  <td style={{ padding: '4px 8px' }} colSpan={3}>Commission</td>
                                  <td style={{ padding: '4px 8px' }}>{fmt(Number(explainMtd.commission) || 0)}</td>
                                </tr>
                              </tbody>
                            </table>
                          </div>
                        </div>
                      )}

                      {/* YOUR EARNINGS AS THE PLAN DECLARES THEM (owner 2026-12-09, §COMMCALC-117).
                          The owner's own words: the report "does not clearly give how much comm a
                          sales rep has earned based on the pdf we generated ... it should be displayed
                          the same way". This is that layout, served already composed by the one home —
                          every declared item in the plan's own order, including the ones this rep
                          earned nothing on. The line detail below STAYS: it answers a different
                          question (WHICH SALES), and this one answers the owner's (WHICH DECLARED
                          ITEMS, and how much). */}
                      {!explainMtd && (
                        <AsDeclaredTable ad={explainPc?.as_declared as AsDeclared | null} />
                      )}

                      {(!explainMtd && explainOk.zero_explanation?.length > 0) && (
                        <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: 'var(--text2)', lineHeight: 1.7 }}>
                          {explainOk.zero_explanation.map((z: string, i: number) => <li key={i}>{z}</li>)}
                        </ul>
                      )}

                      {/* OWNER 2026-08-04: date → numeric trans-id order, every line of a transaction
                          together with its own subtotal, and a category (plan-rule) breakdown/filter.
                          Shared with commission-explain so both drill-downs read identically. The
                          amounts are the engine's own line amounts — display only. */}
                      {/* Rules line detail / dead-rules / why-$0 are RULES-basis explanations — hidden for
                          an exec_mtd rep (the Executive-MTD table above is the whole story for them). */}
                      {!explainMtd && (planLineRows.length > 0 ? (
                        <PlanLineBreakdown rows={planLineRows} compact audience={servedAudience(explainOk)} />
                      ) : (
                        <div style={{ fontSize: 13, color: 'var(--text3)' }}>
                          {explainPc?.plan_name
                            ? `Plan attached, but no rule matched a sale line in ${period}.`
                            : `No plan-mode line detail for ${rep} in ${period}.`}
                        </div>
                      ))}

                      {!explainMtd && planDeadRules.length > 0 && (
                        <div style={{ fontSize: 12, color: 'var(--text2)' }}>
                          <div style={{ fontWeight: 600, marginBottom: 4 }}>Rules that matched nothing</div>
                          <ul style={{ margin: 0, paddingLeft: 18, lineHeight: 1.7 }}>
                            {planDeadRules.map((r: any, i: number) => (
                              <li key={i}>
                                <b>{r.label || '(unnamed rule)'}</b> — expects {r.match_field || 'any'} {r.match_op || 'equals'}
                                {' '}“{r.match_value ?? ''}” ({PLAN_BASIS[r.payout_kind] || r.payout_kind})
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {/* PLAN ATTACHED BUT $0 — the engine's own coverage explanation + this rep's
                          per-rule field distribution (read-only; no auto-fix). Renders nothing unless
                          the backend attached plan_component.zero_diagnosis. Rules-basis only. */}
                      {!explainMtd && <WhyZeroPanel zd={explainPc?.zero_diagnosis} />}
                    </>
                  ) : (
                    <>
                      {explainMm?.note && <div style={{ fontSize: 12, color: 'var(--text3)' }}>{explainMm.note}</div>}
                      {instLineRows.length > 0 ? (
                        <div style={{ overflowX: 'auto' }}>
                          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                            <thead><tr style={{ background: 'var(--surface2)' }}>
                              {/* no "MA says paid" column for ANY viewer (owner 2026-09-28, index §6m): it is the
                                  carrier's statement — the carrier diagnostic keeps it, behind the carrier permission */}
                              {['IMEI', 'Device — Rate plan', 'Category', 'Month', 'Pay period', 'Status / hold reason', 'Paid $', 'Held $', 'MRC'].map(h =>
                                <th key={h} style={{ textAlign: ['Paid $', 'Held $', 'MRC'].includes(h) ? 'right' : 'left', padding: '5px 8px', fontSize: 10, fontWeight: 600, color: 'var(--text2)', whiteSpace: 'nowrap' }}>{h}</th>)}
                            </tr></thead>
                            <tbody>
                              {instLineRows.map((r: any, i: number) => (
                                <tr key={i} style={{ borderTop: '1px solid var(--border)' }}>
                                  <td style={{ padding: '5px 8px', fontFamily: 'monospace' }}>{r.imei || r.mdn || '—'}</td>
                                  <td style={{ padding: '5px 8px' }} title={r.product || ''}>{r.product || '—'}</td>
                                  <td style={{ padding: '5px 8px' }}>{r.device_category || '—'}</td>
                                  <td style={{ padding: '5px 8px' }}>M{r.month_index}</td>
                                  <td style={{ padding: '5px 8px', whiteSpace: 'nowrap' }}>{r.pay_period || '—'}</td>
                                  <td style={{ padding: '5px 8px', color: r.paid ? 'var(--green)' : 'var(--red)' }}>
                                    {r.status_label}{r.hold_detail ? ` · ${r.hold_detail}` : ''}
                                  </td>
                                  <td style={{ padding: '5px 8px', textAlign: 'right', fontWeight: 600 }}>{fmt(r.amount)}</td>
                                  <td style={{ padding: '5px 8px', textAlign: 'right' }}>{r.withheld_amount == null ? '—' : fmt(r.withheld_amount)}</td>
                                  <td style={{ padding: '5px 8px', textAlign: 'right' }}>{r.mrc_at_pay == null ? '—' : fmt(r.mrc_at_pay)}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      ) : (
                        <div style={{ fontSize: 13, color: 'var(--text3)' }}>
                          No sale-triggered multi‑month installments for {rep} in {period}
                          {explainMm && !explainMm.schedules ? ' — no active installment schedule is configured for this org.' : '.'}
                        </div>
                      )}
                    </>
                  )}

                  {/* Stored-vs-live honesty strip: /commission-explain computes LIVE from the current
                      config, while the card above shows what the last Calculate STORED. */}
                  <div style={{ borderTop: '1px solid var(--border)', paddingTop: 10, fontSize: 12, color: 'var(--text2)' }}>
                    {explainRec ? (
                      <>
                        <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap' }}>
                          <span>Stored by last Calculate — Plan: <b>{fmt(explainRec.plan_comm)}</b></span>
                          <span>Sale installments: <b>{fmt(explainRec.installment_comm_sale)}</b></span>
                          <span>Residual ({sourceLabel('raw_mi')}): <b>{fmt(explainRec.residual_installment_comm)}</b></span>
                          <span>Total: <b style={{ color: 'var(--accent)' }}>{fmt(explainRec.total_payout)}</b></span>
                        </div>
                        {drifted && (
                          <div style={{ color: 'var(--c-fg-b45309)', marginTop: 6 }}>
                            ⚠ The breakdown above is computed live from the CURRENT configuration ({fmt(liveTotal || 0)}),
                            which differs from the stored {fmt(storedPlan || 0)} written by the last Calculate.
                            Run Calculate for {period} to store the new numbers.
                          </div>
                        )}
                      </>
                    ) : (
                      <div style={{ color: 'var(--c-fg-b45309)' }}>
                        No plan-mode calculation stored for {period} — the breakdown above is computed live
                        from the current configuration. Run Calculate after the config is in place to store it.
                      </div>
                    )}
                    {explainOpen && (
                    <div style={{ marginTop: 6 }}>
                      <a href={`${EXPLAIN_PAGE}?rep=${encodeURIComponent(rep)}`} style={{ color: 'var(--accent)' }}>
                        🔬 Open the full explain page (assignment trace, MA cross-reference, Excel/PDF export) →
                      </a>
                    </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        )
      })()}
    </div>
  )
}

// SELF-DIAGNOSING "no plan attached" panel (mirrored from commission-explain/page.tsx). Driven by the
// explain response's `diagnosis`. Three cases, in priority order:
//   1. assignment_near_miss — a plan IS assigned, just under a different spelling → one-click link.
//   2. name_bridge no_match with candidates — closest roster people, each with a % + one-click link.
//   3. otherwise (roster name matches but no assignment, or no diagnosis at all) — the attach-plan
//      dropdown as the primary action.
// Any link/attach goes through the standard endpoints; no payout math is touched here.
function NoPlanDiagnosis({ diagnosis, plans, assigning, linking, onAttach, onLink }: {
  diagnosis: any; plans: any[]; assigning: boolean; linking: boolean;
  onAttach: (planId: string) => void; onLink: (posName: string, canonical: string) => void
}) {
  const nb = diagnosis?.name_bridge
  const posName: string = nb?.sales_name || ''
  const near = (diagnosis?.assignment_near_miss || [])[0]
  const cands: any[] = (nb?.candidates || [])
  const isNoMatch = nb?.status === 'no_match'
  const linkLabel = linking ? 'Linking…' : 'These are the same person — link them'
  const hint = (t: string, k?: string) => t
    ? <div key={k} style={{ fontSize: 12, color: 'var(--text3)', marginTop: 6, lineHeight: 1.6 }}>{t}</div> : null

  return (
    <div style={{ marginBottom: 10 }}>
      <div style={{ fontSize: 13, color: 'var(--red)', marginBottom: 8 }}>
        No incentive plan attached to this rep → $0 on the plan component.
      </div>

      {near ? (
        <div style={{ border: '1px solid var(--border)', borderRadius: 6, padding: 10, background: 'var(--surface2)' }}>
          <div style={{ fontSize: 13, color: 'var(--text2)', marginBottom: 8, lineHeight: 1.6 }}>
            A plan <b style={{ color: 'var(--text)' }}>IS</b> assigned to{' '}
            <b style={{ color: 'var(--text)' }}>“{near.scope_value}”</b>
            {near.plan_name ? <> (<b>{near.plan_name}</b>)</> : null} — but this rep’s sales ring under{' '}
            <b style={{ color: 'var(--text)' }}>“{posName}”</b>. The engine compares them exactly, so they don’t match.
          </div>
          <button className="btn btn-primary" disabled={linking || !posName || !near.scope_value}
            onClick={() => onLink(posName, near.scope_value)}>{linkLabel}</button>
        </div>
      ) : (isNoMatch && cands.length > 0) ? (
        <div style={{ border: '1px solid var(--border)', borderRadius: 6, padding: 10, background: 'var(--surface2)' }}>
          <div style={{ fontSize: 13, color: 'var(--text2)', marginBottom: 8, lineHeight: 1.6 }}>
            No roster name matches this POS seller <b style={{ color: 'var(--text)' }}>“{posName}”</b>.
            {' '}Closest roster {cands.length > 1 ? 'people' : 'person'}:
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {cands.slice(0, 3).map((c: any, i: number) => (
              <div key={i} style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                <span style={{ fontSize: 13, color: 'var(--text2)' }}>
                  <b style={{ color: 'var(--text)' }}>{c.name}</b>{c.role ? ` (${c.role})` : ''}
                  {' '}— {Math.round((c.score || 0) * 100)}% match
                </span>
                <button className="btn btn-primary" style={{ padding: '2px 10px', fontSize: 12 }}
                  disabled={linking || !posName || !c.name}
                  onClick={() => onLink(posName, c.name)}>{linkLabel}</button>
              </div>
            ))}
          </div>
        </div>
      ) : plans.length > 0 ? (
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <label style={{ fontSize: 13, color: 'var(--text2)' }}>Attach an incentive plan:&nbsp;
            <select className="select" defaultValue="" disabled={assigning}
              onChange={e => { const v = e.target.value; if (v) { onAttach(v); e.target.value = '' } }}>
              <option value="">Select a plan…</option>
              {plans.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
          {assigning && <span style={{ fontSize: 12, color: 'var(--text3)' }}>Attaching &amp; recomputing this rep…</span>}
        </div>
      ) : (
        <div style={{ fontSize: 12, color: 'var(--text3)' }}>
          No incentive plans configured yet — create one on the Incentive Plans page, then attach it here.
        </div>
      )}

      {/* engine-authored remediation + conclusion — always shown when present */}
      {hint(nb?.remediation, 'rem')}
      {diagnosis?.conclusion && diagnosis.conclusion !== nb?.remediation ? hint(diagnosis.conclusion, 'concl') : null}
    </div>
  )
}
