'use client'
import { useState, useEffect, useMemo, Fragment } from 'react'
import { api, fmt, ORG_ID } from '@/lib/client'
import { usePeriod } from '@/lib/period-context'
import SalaryDrillLink from '@/components/SalaryDrillLink'
import { SendReportButton } from '@/lib/send-report'
import { ExportButtons, type ExportColumn, type ExportPayload } from '@/lib/export'
import { TrendChart } from '@/components/TrendChart'
import { useColumnResize, ResizeHandle } from '@/lib/col-resize'
import EntityPicker from '@/components/EntityPicker'
import StandardFilterBar from '@/components/StandardFilterBar'
import { apiCached, LOOKUP } from '@/lib/cache'
import { emptyStandardFilter, type StandardFilterValue } from '@/lib/standard-filters'
import type { StoreOpt } from '@/lib/market-store-cascade'
import { optionsFromRows } from '@/lib/standard-filters'
import DrillDownPanel, {
  DrillTileLinks, useDrillTile, type DrillExtraColumn, type DrillPanel, type DrillRow,
} from '@/components/DrillDownPanel'
import { narrowPanel, screenKey, agreesToTheCent } from '@/lib/drill-narrow'
import { rowStripe } from '@/lib/surface'

// WHERE THE SEVEN HEADLINE TILES CAME FROM (index §CORE-17.3r). Declaration:
// commcalc/sales_margin_drilldown.py, folded over the SAME store rows and the SAME totals the
// endpoint serves.
//
// `lib/drill-narrow` IS WIRED HERE, and harness_batch18_drilldown.py §F fails the build if it stops
// being: this page folds every tile itself, in the browser, with
// `COLS_BASE.forEach(c => totals[c.key] = rows.reduce(...))` over `rows` — which is `allRows` after
// its own market and store filters. That is the §CORE-17.3d class exactly, so each panel is
// narrowed to that same selection and each tile is READ OFF its narrowed panel rather than reduced
// a second time. A capped panel narrows to null and the drill is then not offered at all.
//
// NET PROFIT DRILLS BECAUSE THE SUBTRACTION IS AT THE ROW (§CORE-17.3k): the server computes
// revenue less rep pay, expenses and phone cost per STORE and this header is the sum of those rows.
//
// WHAT OFFERS NO DRILL, AND WHY: `NP Target` and its attainment (a target is a DECLARED number and
// this report substitutes a platform default for a store nobody set one for, so no row could state
// its provenance honestly — §CORE-17.3m); the `comp_*` columns (display-only — Total Revenue does
// not contain them and Net Profit does not move with them); and the month-of-life ladder columns (a
// re-partition of the very commission the two leg tiles already open). All written up in the
// declaration's header.
const GP_DRILL_COLUMNS: DrillExtraColumn[] = [
  { header: 'Market', get: (r: DrillRow) => String(r.fields?.['market'] ?? '—'),
    sortValue: (r: DrillRow) => String(r.fields?.['market'] ?? '') },
  { header: 'Store code', get: (r: DrillRow) => String(r.fields?.['store code'] ?? '—'),
    sortValue: (r: DrillRow) => String(r.fields?.['store code'] ?? '') },
]

const r2 = (n: number) => Math.round((n || 0) * 100) / 100
// THE TERMS OF THE P&L-BASIS EXPENSE FIGURE, in reader's words. The KEYS are the server's and are
// never respelled; a term the server adds in future renders under its own key rather than being
// dropped, so this map can go stale without losing a figure.
// The three fields the server publishes beside the long-standing columns, so the panel below reads
// them without widening this page's typing. OPTIONAL by design: a tenant or month whose payload
// predates them renders no panel rather than a zero.
interface PlBasisTotals {
  expenses_pl_basis?: number
  expenses_pl_basis_terms?: Record<string, number>
  expenses_pl_basis_note?: string
}

// WHAT THE NET PROFIT FIGURE RESTS ON (§58.8, owner report 2026-12-09: "the p&l, gross profit,
// account module numbers are totally different when we check the net profit"). The server publishes
// the unplaced dollars THIS figure counts, decomposed by which feed produced them, the payment types
// a declaration does not place, and its own basis sentence. All OPTIONAL: a payload that predates
// them renders no panel rather than a zero, and none of it is re-derived on this page — the whole
// point is that the figure and its caveat come from the same fold.
interface NetProfitBasis {
  net_profit_rests_on_unclassified?: number
  net_profit_unclassified_by_producer?: Record<string, number>
  net_profit_unclassified_reconciliation?: NpReconciliation
  pay_rows_with_no_store?: { rows?: number; amount?: number }
  pay_unplaced_types?: PayUnplacedType[]
  net_profit_basis?: string
  net_profit_note?: string
}
// WHAT THE BOOKS SAY NET INCOME IS (§58.9, owner report 2026-12-12: "gross profit numbers still
// dont match up with teh account module or the p&l they are all 3 different numbers for net
// income"). The P&L report and the Account module publish ONE figure — they read the same stored
// statement — and this report publishes another, because it books no device cost at all. So the
// books' own net income is QUOTED here beside this report's gross-profit figure, with the
// difference stated by the server. Nothing below is re-derived on the page: a second subtraction
// on screen is how a fourth number would appear.
// THE BOOKS' OWN VERDICT ON HOW COMPLETE THE FIGURE IS (owner report 2026-12-26, §ACCOUNT-10).
// FOUR states, never two: complete / incomplete / not_measured / not_stated. Typed, not `any` —
// the page carries an explicit-`any` ratchet and a new payload read gets an interface.
interface StatementCompleteness {
  state?: string
  horizon?: string | null
  basis?: string | null
  short?: string[]
  month_state?: string | null
  note?: string
}
interface NetIncomeBasis {
  gp_basis?: number
  pl_basis?: number | null
  difference?: number | null
  pl_computed_at?: string | null
  stores_quoted?: number
  stores_with_no_statement?: string[]
  note?: string
  completeness?: StatementCompleteness | null
}
interface NetIncomeTotals {
  net_income_pl_basis?: number | null
  net_income_basis?: NetIncomeBasis
}
// WHAT THE MI RESIDUAL FIGURE RESTS ON (§19.28b, owner report 2026-12-10: "Mi is not showing
// accuratley for october"). A month-to-date carrier report filed under a month is frozen at
// whatever day it was pulled, so October's was pulled on the 9th and read a quarter of its
// neighbours with nothing on screen saying the month was partial. All OPTIONAL and all QUOTED: the
// page re-derives none of it, because the figure and the caveat must come from one fold.
interface MiVintage {
  as_of?: string | null
  period_last_day?: string | null
  complete?: boolean | null
  days_short?: number | null
  basis?: string | null
  upper_bound?: boolean
  rows?: number
  rows_with_a_payout?: number
}
interface MiBasis {
  mi?: number
  mi_vintage?: MiVintage
  mi_by_producer?: Record<string, number>
  mi_note?: string
}

interface NpReconciliation {
  decided_by_this_engine?: number
  on_a_store_row?: number
  difference?: number
}
interface PayUnplacedType {
  payment_type: string
  amount: number
  rows: number
  declared_category?: string | null
  reason: string
}

// The producers, in reader's words. KEYS are the server's and are never respelled, so a producer it
// adds later renders under its own key instead of vanishing. These are ADDENDS and nothing else:
// the first draft of this map also held two VIEWS of the same money, so the headline figure was
// printed a second time in the breakdown beneath it, as if it were another source.
const NP_PRODUCER_LABELS: Record<string, string> = {
  pay_detail: 'carrier payment feed',
  ma_carrier_income: 'VidaPay / master-agent income',
}
// The two producers of the MI column. NO DATABASE NAME IN RENDERED COPY (§19.38): the reader needs
// to know which carrier report the money came from, not which table holds it.
const MI_PRODUCER_LABELS: Record<string, string> = {
  residual_feed: 'carrier residual report',
  ma_carrier_income: 'master-agent residual income',
}

const PL_BASIS_TERM_LABELS: Record<string, string> = {
  store_expense_sheet: 'store expense sheet',
  rep_pay: 'rep pay',
  opex_off_the_sheet: 'opex with no sheet row',
  no_store_expense: 'expense at no store',
}
const shortPeriod = (p: string) => {
  const m = String(p || '').match(/^([A-Za-z]+)\s+(\d{4})$/)
  return m ? `${m[1].slice(0, 3)} '${m[2].slice(2)}` : p
}

interface StoreRow {
  store: string; store_code: string; market: string
  /** QUOTED, not computed here (§58.9): this store's own net income as the books state it, from the
   *  Account module's stored statement. `null`/absent = the books place no money at this store this
   *  month, which is NOT $0.00 and renders as a dash. */
  net_income_pl_basis?: number | null
  /** Every UPPER spelling the org's vocabulary knows for this row's store (§58.10), stamped by the
   *  server from the same index the shared store picker's options come from — so a pick made in the
   *  roster's words binds the row whatever words the row itself carries. */
  filter_keys?: string[]
  acc_gp: number; setup_gp: number; phone_sales: number; plan_gp: number; other_gp: number
  comm: number; reimb: number; mdf: number; chargeback: number; unmapped: number
  comp_comm: number; comp_reimb: number; comp_mdf: number
  // Comprehensive-Comp money the org declared as a chargeback, and money it has never declared
  // at all (§58.7). The second one used to render as commission — $418,922.21 of August 2026
  // reimbursement did, which is the defect these two columns make impossible to repeat.
  comp_chb: number; comp_unmapped: number
  // COMMISSION LEG SPLIT (owner 2026-08-04) — a decomposition of the columns above, never an addition:
  // comm_m1 + comm_m2_12 + comm_unsplit === comm, and likewise for comp_comm / mi / atu.
  comm_m1: number; comm_m2_12: number; comm_unsplit: number
  comp_comm_m1: number; comp_comm_m2_12: number; comp_comm_unsplit: number
  mi_m1: number; mi_m2_12: number; mi_unsplit: number
  atu_m1: number; atu_m2_12: number; atu_unsplit: number
  // ONE COLUMN PER MONTH-OF-LIFE (owner report 2026-09-21: "display each months commission in
  // separate column so we see what is going on"). `comm_ladder` is {rung: $} for THIS store — the
  // rungs the DATA carries, keyed by the server's one home (commission_legs.ladder_key), plus the
  // 'unknown' rung which is its OWN column and is never folded into a month. The flat
  // `comm_month_<n>` / `comm_month_unlabelled` companions ride alongside so the CSV carries them.
  comm_ladder?: Record<string, number>
  [k: `comm_month_${string}`]: any
  mi: number; atu: number; total_rev: number
  rep_pay: number; exp_total: number; net_phone_cost: number
  /** The labour share of `exp_total` — the figure the salary drill-down explains. NULL (not 0)
   *  when the org's payroll-row vocabulary was not resolved, because a $0.00 salary column would
   *  say this store paid nobody. */
  salary_total?: number | null
  net_profit: number; net_excl_mdf: number; net_profit_target?: number; net_profit_attainment?: number
}

// The By-Rep view's row shape (data.rep_rows) — named so the export columns aren't `any`.
interface RepRow {
  rep: string; storeops_name?: string; store?: string
  acc_gp?: number; setup_gp?: number; phone_sales?: number; plan_gp?: number; comm_earned?: number
}

// `quoted` (§58.9): a figure this report did not compute — it is another producer's, quoted. A
// quoted column is NEVER summed on this page (summing per-store net income is not the company's
// net income, and a page-side subtotal would be a fourth answer to the owner's question), and an
// absent value renders as a DASH, because a store the books place no money at has no statement
// and that is not $0.00.
interface ColDef { key: string; label: string; group: string; bold?: boolean; red?: boolean; highlight?: boolean; leg?: boolean; month?: boolean; title?: string; quoted?: boolean }
// One row of the server's commission-leg card. `unsplit_fields` / `unsplit_why` are present only on the
// Commission row of a master-agent-fed org, naming the export columns that are not commission legs.
type LegSource = { key: string; label?: string; splits_on?: string; m1?: number; m2_12?: number
                   unsplit?: number; total?: number; identity_ok?: boolean
                   unsplit_fields?: string[]; unsplit_why?: string
                   // BOTH bases, labelled (owner 2026-09-21): the sheet's EARNED ladder and the cash
                   // RECEIVED ladder, each {basis, basis_label, months: {rung: $}, total}. `basis` says
                   // which one this org BOOKS, i.e. which one the money column above actually is.
                   basis?: string; basis_label?: string
                   earned?: { basis?: string; basis_label?: string; months?: Record<string, number>; total?: number }
                   received?: { basis?: string; basis_label?: string; months?: Record<string, number>; total?: number } }

// ── PER-STORE MONTH-OF-LIFE TREND (owner ask 2026-10-15, index §COMMCALC-12) ─────────────────────
// Owner, verbatim, on the prospect table that showed the M1..M12 rungs side by side for two months:
// "this is a good insight , this means we need to see these numbers as a report sisde by sie as shown
// above for each store to analyze , create one".
// The server does all of it (`GET /commcalc/commission-leg-store-trend` — the SAME money as the leg
// trend below, pivoted store-major). These types mirror that payload exactly; nothing here computes a
// dollar, a rung or a delta, and the rung COLUMNS come from the payload's own `ladder_months` so an
// M13 is a column the day the feed carries one.
type LegRungMap = Record<string, number>
interface LegStoreCell {
  period: string; m1: number; m2_12: number; unsplit: number; total: number
  partial: boolean            // the month has not finished — shown, but never a trend endpoint
  ladder: LegRungMap
}
interface LegWorstRung {
  key: string; label: string; delta: number; from: number; to: number; delta_pct: number | null
}
interface LegStoreRow {
  store_key: string | null; store: string; store_code: string; market: string
  unattributed: boolean       // carrier money that matched NO store: its own row, never spread
  months: Record<string, LegStoreCell>; ladder: LegRungMap
  total: number; complete_total: number
  first: string | null; last: string | null
  delta: number | null; delta_pct: number | null
  m1_delta: number | null; m1_delta_pct: number | null
  m2_12_delta: number | null; m2_12_delta_pct: number | null
  worst_rung: LegWorstRung | null
}
interface LegStoreTrend {
  months: string[]; partial_months: string[]
  stores: LegStoreRow[]; totals: LegStoreRow
  ladder_months: string[]; ladder_labels: Record<string, string>
  ties: Record<string, { shown: number; company: number; ok: boolean; gap: number }>
  all_ties: boolean; notes: string[]
  store_basis: string; reads_down_note: string; unattributed_label: string
}

// Owner directive 2026-08-04: the Commission column is split into the 1st-month leg and the M2–M12
// trailing legs. They are SUB-columns of Commission (Commission itself stays, so nothing that read this
// report before reads differently) and are shown/hidden together by the 🧩 toggle — which the exports
// follow, per WYSIWYG. "Unsplit" only appears when the org actually has money whose source states no
// month-of-life, so a fully-mapped tenant sees exactly the two columns that were asked for.
const COLS_BASE: ColDef[] = [
  { key: 'acc_gp',       label: 'Acc GP',      group: 'Revenue' },
  { key: 'setup_gp',     label: 'Setup GP',    group: 'Revenue' },
  { key: 'phone_sales',  label: 'Phone Sales', group: 'Revenue' },
  { key: 'plan_gp',      label: 'Plan GP',     group: 'Revenue' },
  { key: 'other_gp',     label: 'Other',       group: 'Revenue' },
  { key: 'comm',         label: 'Commission',  group: 'Payments' },
  { key: 'comm_m1',      label: '· 1st Month',  group: 'Payments', leg: true,
    title: 'Commission received in the SAME month the number activated.' },
  { key: 'comm_m2_12',   label: '· M2–M12',     group: 'Payments', leg: true,
    title: 'Commission received for a number that activated in an EARLIER month (the trailing legs).' },
  { key: 'comm_unsplit', label: '· Unsplit',    group: 'Payments', leg: true,
    title: 'Commission whose source states no month-of-life, so it is honestly left unattributed. Map these labels on Commission received over M1-M12.' },
  { key: 'reimb',        label: 'Re-imb',      group: 'Payments' },
  { key: 'mdf',          label: 'MDF',         group: 'Payments' },
  { key: 'comp_comm',    label: 'Comp Comm',   group: 'Payments' },
  { key: 'comp_reimb',   label: 'Comp Rebate', group: 'Payments' },
  { key: 'comp_mdf',     label: 'Comp MDF',    group: 'Payments' },
  { key: 'comp_chb',     label: 'Comp Chargeback', group: 'Payments',
    title: 'Comprehensive-Comp money this company declared as a chargeback. Its own column — never netted into Comp Comm.' },
  { key: 'comp_unmapped', label: 'Comp Unclassified', group: 'Payments',
    title: 'Comprehensive-Comp money this company has not declared a payment category for, and no keyword rule resolved. It is NOT commission: declare the payment type on the Payment Categories screen to classify it.' },
  { key: 'chargeback',   label: 'Chargebacks', group: 'Payments' },
  { key: 'mi',           label: 'MI',          group: 'Payments' },
  { key: 'atu',          label: 'ATU',         group: 'Payments' },
  { key: 'total_rev',    label: 'Total Rev',   group: 'Summary', bold: true },
  { key: 'rep_pay',      label: '−Rep Pay',    group: 'Deductions', red: true },
  { key: 'exp_total',    label: '−Expenses',   group: 'Deductions', red: true },
  // ★ THE SALARY INSIDE THOSE EXPENSES, ON ITS OWN SO IT CAN BE DRILLED ★ (§STOREOPS-21, owner
  // directive 2026-12-16). Offering the drill on −Expenses would explain the salary part and call
  // it the whole; this column is the part the per-person rows actually add up to.
  { key: 'salary_total', label: 'of which Salary', group: 'Deductions', red: true, quoted: true,
    title: 'The wages and salary inside −Expenses — the same figure the P&L books, produced by the payroll report. Blank means this company has not told us which of its expense rows are payroll, which is not $0.00. Click it (with the salary drill-down permission) to see each person, their hours and their rate.' },
  { key: 'net_phone_cost', label: '−Phone Cost', group: 'Deductions', red: true },
  // NOT "Net Profit" ANY MORE (owner report 2026-12-26). This column books no device cost at all,
  // carries rep pay outside operating expenses and nets accessories on its own basis, so the word
  // it was printed under was the whole of the owner's four-time complaint. The figure is unchanged
  // and the payload key is unchanged — only the claim it makes on screen is.
  { key: 'net_profit',   label: 'GP-basis profit',  group: 'Summary', bold: true, highlight: true,
    title: 'This report\u2019s own gross-profit basis \u2014 NOT net income. It books no device cost (device sales and the carrier reimbursement cancel), carries rep pay in its own column rather than inside operating expenses, and nets accessories on its own basis. The books\u2019 figure is the Net Income column beside it.' },
  { key: 'net_income_pl_basis', label: 'Net Income (books)', group: 'Summary', bold: true, quoted: true,
    title: 'Net income as the books state it — this store\u2019s own P&L for the month, quoted from the Account module, the same figure the P&L report shows. Blank means the books place no money at this store this month, which is not $0.00. It is NOT the Net Profit column beside it: this report books no device cost.' },
  { key: 'net_profit_target', label: 'NP Target', group: 'Summary' },
  { key: 'net_excl_mdf', label: 'Excl. MDF',  group: 'Summary' },
]

// The four money columns the leg split decomposes, with the source that makes each splittable — shown
// verbatim on the page so nobody has to trust an unexplained number.
const LEG_SOURCE_ROWS: { key: string; label: string }[] = [
  { key: 'comm',      label: 'Commission received' },
  { key: 'comp_comm', label: 'Comp Comm' },
  { key: 'mi',        label: 'MI residual' },
  { key: 'atu',       label: 'ATU residual' },
]

export default function GPReportPage() {
  const { period } = usePeriod()
  const [view, setView] = useState<'store'|'rep'>('store')
  // The WHOLE StandardFilterValue is the state, so a dimension this page does not read itself
  // (the manager pick) is not dropped on the round trip through the bar. Rebuilding the value
  // inline from two arrays gave the bar a second, shorter memory of the reader's pick.
  const [filt, setFilt] = useState<StandardFilterValue>(() => emptyStandardFilter())
  const selMarkets = filt.markets
  const selStores = filt.stores
  const [selReps, setSelReps] = useState<string[]>([])   // RULE FIVE rep(s) multi — applies to the By-Rep view
  const [data, setData] = useState<any>({})
  const [loading, setLoading] = useState(true)
  const [markets, setMarkets] = useState<string[]>([])
  const [gpTrend, setGpTrend] = useState<any>(null)   // month-over-month net-profit chart on top
  const [showComp, setShowComp] = useState(false)     // expand the 'Other' GP bucket department breakdown
  const [showLegs, setShowLegs] = useState(true)      // 🧩 1st-month vs M2–M12 commission sub-columns
  const [legTrend, setLegTrend] = useState<any>(null) // month-over-month M1 vs M2–M12 (owner 2026-08-04)
  const [legLadder, setLegLadder] = useState(false)   // expand the per-month-of-life ladder table
  const [showMonths, setShowMonths] = useState(false) // 📅 one column per month-of-life (owner 2026-09-21)
  // 🏪 the per-store grid, months side by side (owner 2026-10-15, §COMMCALC-12). Fetched only when
  // opened — the store axis costs an extra grain on the server, and nobody pays for it unopened.
  const [legStores, setLegStores] = useState(false)
  const [legStoreTrend, setLegStoreTrend] = useState<LegStoreTrend | null>(null)
  const [legStoreOpen, setLegStoreOpen] = useState<string | null>(null)  // the expanded store's rungs
  const cw = useColumnResize()                          // auto-fit + user-resizable columns
  // ONE STORE PICKER ON EVERY REPORT (owner report 2026-12-12, §58.10: *"the store filter in p&l
  // should be same as in the gross profit"*). This page had its own market TOGGLES and an "+ Add
  // store filter" select built from its own rows, the P&L had the shared bar over this month's
  // statement scopes, and the Account module had no filter at all — three answers to "which stores
  // may I filter by" for one tenant. All three now offer the org's ROSTER
  // (`GET /core/filter-options`) through the shared <StandardFilterBar> cascade.
  //
  // The rows still filter in the BROWSER here, deliberately: every tile on this page is re-folded
  // from the rows on screen, and a refetch per filter tick would cost a 10-20 second request. The
  // roster can spell a store differently from this report's row key, so the server stamps each row
  // with every spelling that names its store (`filter_keys`, resolved from the one vocabulary the
  // roster and the P&L matcher are built from) and the match is made against that.
  const [fopts, setFopts] = useState<{ stores?: StoreOpt[]; markets?: string[] }>({})
  useEffect(() => {
    apiCached(`/api/v1/core/filter-options?org_id=${ORG_ID}`, LOOKUP)
      .then((d: { stores?: { store?: string; id?: string; address?: string; market?: string }[]; markets?: string[] } | null) => setFopts({
        stores: (d?.stores || []).map(o => ({ id: String(o.store ?? o.id ?? o.address ?? ''),
                                              label: String(o.store ?? o.address ?? ''),
                                              market: o.market || undefined }))
          .filter(o => o.id),
        markets: d?.markets || [],
      }))
      .catch(() => setFopts({}))
  }, [])

  useEffect(() => {
    setLoading(true)
    api(`/api/v1/commcalc/gp/${encodeURIComponent(period)}?org_id=${ORG_ID}`)
      .then(d => {
        setData(d || {})
        if (d?.store_rows) {
          const mkts = [...new Set(d.store_rows.map((r: StoreRow) => r.market).filter(Boolean))].sort() as string[]
          setMarkets(mkts)
        }
      })
      .catch(console.error)
      .finally(() => setLoading(false))
  }, [period])
  // Commission-leg trend — 12 months ending at the page's period (RULE FIVE: the period filter drives
  // it), refetched when the market/store filter changes so what you see is what the chart charts.
  useEffect(() => {
    const qs = new URLSearchParams({ period, months: '12', org_id: ORG_ID })
    if (selMarkets.length) qs.set('market', selMarkets.join(','))
    if (selStores.length) qs.set('store', selStores.join(','))
    api(`/api/v1/commcalc/commission-leg-trend?${qs.toString()}`).then(setLegTrend).catch(() => setLegTrend(null))
  }, [period, selMarkets, selStores])
  // The per-store grid — the SAME window and the SAME filters, so the grid and the chart above it can
  // never be about different months or different stores.
  useEffect(() => {
    if (!legStores) return
    const qs = new URLSearchParams({ period, months: '12', org_id: ORG_ID })
    if (selMarkets.length) qs.set('market', selMarkets.join(','))
    if (selStores.length) qs.set('store', selStores.join(','))
    api(`/api/v1/commcalc/commission-leg-store-trend?${qs.toString()}`)
      .then((d: LegStoreTrend) => setLegStoreTrend(d)).catch(() => setLegStoreTrend(null))
  }, [legStores, period, selMarkets, selStores])
  // Net-profit + revenue trend for the chart on top (cross-period, fetched once).
  useEffect(() => { api(`/api/v1/commcalc/gp-trend?months=6&org_id=${ORG_ID}`).then(setGpTrend).catch(() => {}) }, [])

  const gpTrendData = useMemo(() => (gpTrend?.months || []).map((p: string) => {
    let np = 0, rev = 0
    if (!selMarkets.length) { const c = (gpTrend?.company || []).find((x: any) => x.period === p); np = c?.net_profit || 0; rev = c?.total_rev || 0 }
    else (gpTrend?.stores || []).filter((s: any) => selMarkets.includes(s.market)).forEach((s: any) => { const pt = s.series.find((x: any) => x.period === p); np += pt?.net_profit || 0; rev += pt?.total_rev || 0 })
    return { name: shortPeriod(p), net_profit: r2(np), total_rev: r2(rev) }
  }), [gpTrend, selMarkets])

  // Commission-leg chart data (server already applied the market/store filter, so this is a straight map).
  const legTrendData = (legTrend?.company || []).map((c: any) => ({
    name: shortPeriod(c.period), m1: r2(c.m1 || 0), m2_12: r2(c.m2_12 || 0), unsplit: r2(c.unsplit || 0),
  }))
  // The shared bar owns the two arrays this page already filtered on, so nothing downstream of
  // `selStores` / `selMarkets` changes — only where the OPTIONS come from and how a pick is matched.
  const onFilt = (v: StandardFilterValue) => setFilt(v)
  const cascadeStores: StoreOpt[] = fopts.stores || []
  // A pick is matched against every spelling the server says names that row's store, and against
  // the row's own key — so a row the vocabulary does not know stays selectable rather than
  // becoming unfilterable, and a roster spelling the rows do not use still binds.
  const picked = new Set(selStores.map(x => String(x).trim().toUpperCase()))
  const storePicked = (r: { store?: string; filter_keys?: string[] }): boolean => {
    if (!picked.size) return true
    if (picked.has(String(r.store || '').trim().toUpperCase())) return true
    return (r.filter_keys || []).some(k => picked.has(String(k).trim().toUpperCase()))
  }
  const allRows: StoreRow[] = data.store_rows || []
  // The 'Unsplit' sub-column earns its place only when this org actually HAS money whose source states
  // no month-of-life; otherwise the owner gets exactly the two columns asked for.
  const anyUnsplit = allRows.some(r => Math.abs(r.comm_unsplit || 0) > 0.004)
  // ── ONE COLUMN PER MONTH-OF-LIFE (owner report 2026-09-21) ────────────────────────────────────
  // "the m2-m6 commission is 375% of the mrc … research where this is going wrong and display each
  // months commission in separate column so we see what is going on".
  //
  // The column LIST comes from the server (`commission_legs.ladder_months` — the rungs the feed
  // actually carries), never from a count written here. That is the point: a schedule the owner
  // believes runs to M6 that turns out to pay an M7 must show an M7 COLUMN, and a hardcoded 6 or 12
  // would have hidden it. The Unlabelled rung is its own column, always last, never folded into a
  // month — money whose label states no month-of-life is a finding, not an M1.
  const legsBlock = data.commission_legs || {}
  const monthKeys: string[] = legsBlock.ladder_months || []
  const monthLabels: Record<string, string> = legsBlock.ladder_month_labels || {}
  const monthCols: Record<string, string> = legsBlock.ladder_columns || {}
  const unknownKey: string = legsBlock.ladder_unknown_key || 'unknown'
  const MONTH_COLS: ColDef[] = monthKeys.map(k => ({
    key: monthCols[k] || `comm_month_${k}`,
    label: `· ${monthLabels[k] || k}`,
    group: 'Payments', month: true,
    title: k === unknownKey
      ? 'Commission whose product label states NO month-of-life. It is shown as itself — never folded into M1, never dropped. Map these labels on Commission received over M1-M12.'
      : `Commission received on the ${monthLabels[k]} leg — the ${k}${k === '1' ? 'st' : 'th'} month of the subscriber's life. Its own column so a leg that is short, or a leg that should not exist at all, is visible.`,
  }))
  // Accessory-column label comes from the server payload (config-driven basis, mig 932 — 'sales'
  // = sell price, house default → 'Acc Sales'; 'gp' opt-back → 'Acc GP'). Never hardcoded here.
  const accLabel: string = data.acc_label || 'Acc Sales'
  const COLS: ColDef[] = COLS_BASE.filter(c =>
    !c.leg ? true : (showLegs && (c.key !== 'comm_unsplit' || anyUnsplit)))
    .map(c => (c.key === 'acc_gp' ? { ...c, label: accLabel } : c))
  // The month columns sit immediately after the LAST surviving Commission column, so the eye reads
  // Commission → 1st Month → M2–M12 → M1 → M2 → … → Unlabelled left to right. Anchoring on "the
  // last one that survived" rather than on a named key means the splice cannot land in the wrong
  // place when the Unsplit sub-column is absent (a fully-mapped org) or the leg toggle is off.
  const COMM_BLOCK = new Set(['comm', 'comm_m1', 'comm_m2_12', 'comm_unsplit'])
  if (showMonths && MONTH_COLS.length) {
    let at = -1
    COLS.forEach((c, i) => { if (COMM_BLOCK.has(c.key)) at = i })
    if (at >= 0) COLS.splice(at + 1, 0, ...MONTH_COLS)
  }
  const marketPicked = new Set(selMarkets.map(m => String(m).trim().toUpperCase()))
  const rows: StoreRow[] = allRows.filter(r => {
    if (marketPicked.size && !marketPicked.has(String(r.market || '').trim().toUpperCase())) return false
    return storePicked(r)
  })
  // Every spelling of a picked store, so the By-Rep view below can match a rep row's store without
  // the leading-street-number guess it used to make.
  const pickedKeys = new Set<string>()
  allRows.filter(storePicked).forEach(r => {
    pickedKeys.add(String(r.store || '').trim().toUpperCase())
    ;(r.filter_keys || []).forEach(k => pickedKeys.add(String(k).trim().toUpperCase()))
  })
  const allRepRows: any[] = (data.rep_rows || [])
  const repName = (r: any) => r.storeops_name || r.rep
  // RULE FIVE rep(s) picker options — from the already-org-scoped rep rows (pick-don't-type §3b).
  const repOpts = useMemo(() => optionsFromRows(allRepRows, { rep: repName }).reps, [allRepRows])
  // The By-Rep view honors the store filter (existing) AND the new rep-multi (AND-composed).
  const repRows: any[] = allRepRows.filter((r: any) =>
    // §58.10: matched on the store's own declared spellings, not on its leading street number —
    // that guess sent one store's reps to another store wherever two addresses start with the
    // same number, which is exactly the fail-closed rule the P&L's matcher already applies.
    (!selStores.length || pickedKeys.has(String(r.store || '').trim().toUpperCase())) &&
    (!selReps.length || selReps.includes(repName(r))))
  const totals: any = {}
  // Totalled over COLS_BASE (the FULL set), not the visible COLS — the leg tiles/exports must have their
  // numbers even while the 🧩 sub-columns are collapsed.
  COLS_BASE.forEach(c2 => { totals[c2.key] = rows.reduce((s, r) => s + ((r as any)[c2.key] || 0), 0) })
  // THE PANELS, NARROWED TO THE ROWS ON SCREEN — the same selection `rows` is, matched on the row
  // key the server served with every drill row. The key is the STORE as this page spells it, which
  // is the key its own market/store filter acts on, so the panel and the tile are one selection.
  const gpPanels: Record<string, DrillPanel> = data?.drilldown || {}
  const gpKeys = new Set(rows.map(r => screenKey({ store: r.store })))
  const gpKeep = (_r: DrillRow, k: string) => gpKeys.has(k)
  const gpNarrowed: Record<string, DrillPanel> = {}
  Object.keys(gpPanels).forEach(k => { const p = narrowPanel(gpPanels[k], gpKeep); if (p) gpNarrowed[k] = p })
  // Each tile reads its number OFF its narrowed panel where the two agree to the cent, through the
  // SHARED gate — and keeps this page's own fold where they do not, which is what happens for a
  // store-scoped caller (the endpoint's `totals` are company-wide and are not re-folded after
  // scoping). A disagreement therefore costs the drill link and never the number.
  const gpTile = (k: string): number => {
    // `totals` is this page's own fold and is already loosely typed, so no cast is needed here —
    // and a redundant one would add to the `no-explicit-any` debt the frontend ratchet pins.
    const n = totals[k] || 0
    return agreesToTheCent(gpNarrowed[k], n) ? Number(gpNarrowed[k]?.figure?.amount ?? n) : n
  }
  const gpDrill = useDrillTile(gpNarrowed, (k, p) => agreesToTheCent(p, totals[k] || 0))
  // QUOTED FROM THE SERVER'S OWN TOTALS, not from `totals` above (this page's fold of the filtered
  // rows). `expenses_pl_basis` is the figure meant to equal the statement's operating expenses, so
  // re-deriving it here would reintroduce the very loss it exists to repair.
  // Typed rather than `any`: the frontend ratchet pins this file's explicit-`any` count, and a new
  // one here would be debt added by a change whose whole subject is a figure being exact.
  const srvTotals: Partial<PlBasisTotals> = (data?.totals || {}) as Partial<PlBasisTotals>
  const plBasis: number | null = typeof srvTotals.expenses_pl_basis === 'number'
    ? srvTotals.expenses_pl_basis : null
  const plTerms: [string, number][] = Object.entries(srvTotals.expenses_pl_basis_terms || {})
    .filter((e): e is [string, number] => typeof e[1] === 'number' && e[1] !== 0)
  const plNote: string = typeof srvTotals.expenses_pl_basis_note === 'string'
    ? srvTotals.expenses_pl_basis_note : ''
  // QUOTED, exactly as the expense basis above is. `npUnclassified` is the server's own fold of the
  // column the rows were bucketed into; summing the visible rows here would answer a different
  // question (the filter's) and could disagree with the note printed beside it.
  const npSrv: Partial<NetProfitBasis> = (data?.totals || {}) as Partial<NetProfitBasis>
  const npUnclassified: number | null = typeof npSrv.net_profit_rests_on_unclassified === 'number'
    ? npSrv.net_profit_rests_on_unclassified : null
  const npProducers: [string, number][] = Object.entries(npSrv.net_profit_unclassified_by_producer || {})
    .filter((e): e is [string, number] => typeof e[1] === 'number' && e[1] !== 0)
  const npUnplaced: PayUnplacedType[] = Array.isArray(npSrv.pay_unplaced_types)
    ? npSrv.pay_unplaced_types : []
  const npRecon: NpReconciliation = npSrv.net_profit_unclassified_reconciliation || {}
  // Shown only when the two producers do NOT add up to what the store rows carry, because a
  // reconciliation that always holds is noise on the screen and the one that does not is the fact.
  const npReconDiff: number = typeof npRecon.difference === 'number' ? npRecon.difference : 0
  const npNoStore = npSrv.pay_rows_with_no_store || {}
  const npNote: string = typeof npSrv.net_profit_note === 'string' ? npSrv.net_profit_note : ''
  // ANYTHING UNPLACED, never the netted dollar total. Two undeclared types of +10,000 and -10,000
  // net to zero, and gating the headline on the total put "every dollar was placed" directly above
  // a table naming both of them. A net of zero is not the absence of a hole.
  const npHasHole: boolean = (npUnclassified || 0) !== 0 || npUnplaced.length > 0
    || npProducers.length > 0
  const npBasis: string = typeof npSrv.net_profit_basis === 'string' ? npSrv.net_profit_basis : ''
  // THE BOOKS' NET INCOME, QUOTED (§58.9). `pl_basis === null` is "the books have not been computed
  // for this month", which is not a zero and must not render as one — so the panel shows the
  // server's sentence and no figure at all in that case.
  const niSrv: Partial<NetIncomeTotals> = (data?.totals || {}) as Partial<NetIncomeTotals>
  const niBasis: NetIncomeBasis = niSrv.net_income_basis || {}
  const niNote: string = typeof niBasis.note === 'string' ? niBasis.note : ''
  const niPl: number | null = typeof niBasis.pl_basis === 'number' ? niBasis.pl_basis : null
  const niGp: number | null = typeof niBasis.gp_basis === 'number' ? niBasis.gp_basis : null
  const niDiff: number | null = typeof niBasis.difference === 'number' ? niBasis.difference : null
  const niMissing: string[] = Array.isArray(niBasis.stores_with_no_statement)
    ? niBasis.stores_with_no_statement : []
  // QUOTED, never judged here: the state and the short lines come off the server's own verdict.
  const niComplete: string = typeof niBasis.completeness?.state === 'string'
    ? niBasis.completeness.state : ''
  const niShort: string[] = Array.isArray(niBasis.completeness?.short)
    ? (niBasis.completeness?.short as string[]) : []
  // QUOTED from the server's own fold of the residual slice. Summing the rows on screen could not
  // answer this at all: a pull DATE is not a column of any store row.
  const miSrv: Partial<MiBasis> = (data?.totals || {}) as Partial<MiBasis>
  const miVin: MiVintage = miSrv.mi_vintage || {}
  const miNote: string = typeof miSrv.mi_note === 'string' ? miSrv.mi_note : ''
  const miProducers: [string, number][] = Object.entries(miSrv.mi_by_producer || {})
    .filter((e): e is [string, number] => typeof e[1] === 'number' && e[1] !== 0)
  // THE WARNING IS GATED ON `complete === false` ALONE, never on the dollar figure. A provisional
  // month looks exactly like a quiet one on the number, which is the whole reason this panel
  // exists; and `null` is "cannot tell", which is not a warning and is not an all-clear either.
  const miProvisional: boolean = miVin.complete === false
  // Per-source leg decomposition of the CURRENTLY FILTERED rows. `total` is each source's own existing
  // column, unchanged; `ok` is the identity the owner asked to be able to trust — the parts must add
  // back to it. It is recomputed here from the rows on screen (not taken from the server) precisely so
  // the filtered view proves itself.
  const legRows = LEG_SOURCE_ROWS.map(({ key, label }) => {
    const m1 = totals[`${key}_m1`] || 0, m2 = totals[`${key}_m2_12`] || 0, un = totals[`${key}_unsplit`] || 0
    const tot = totals[key] || 0
    return { key, label, m1, m2, un, tot, ok: Math.abs(r2(m1 + m2 + un) - r2(tot)) < 0.01 }
  })
  const legOk = legRows.every(l => l.ok)
  const legCfg = data?.commission_legs?.config
  const legSources: LegSource[] = data?.commission_legs?.sources || []
  const legSourceHow: Record<string, string> = Object.fromEntries(
    legSources.map(x => [x.key, x.splits_on || '']))
  // When the Commission column is fed by the VidaPay/master-agent export there are no carrier LABELS to
  // map — the leg is the column name, and the activation-order margin columns simply are not commission
  // legs (owner 2026-08-04). The server names those columns so this page can explain the Unsplit figure
  // instead of pointing at a label-mapping screen that cannot resolve it.
  const commSrc = legSources.find(x => x.key === 'comm')
  const commUnsplitFields: string[] = commSrc?.unsplit_fields || []
  const commUnsplitWhy: string = commSrc?.unsplit_why || ''
  // Which BASIS this org books (mig 314 `pl_ma_month_spiff_source`) — read from the server payload,
  // never decided here, so the Gross Profit report and the P&L can never name different money.
  const commBasisKey: string = commSrc?.basis || ''
  const commBasisLabel: string = commSrc?.basis_label || ''

  // ONE READ OF A ROW'S CELL (§58.9). A quoted column may legitimately be ABSENT, so "no figure"
  // and "zero" must be two different values here rather than both arriving as 0 — which is what a
  // `|| 0` on every column did. A column this report computes itself is never absent, so its 0
  // stays a 0.
  const cellOf = (r: StoreRow, c: ColDef): number | null => {
    const v = (r as unknown as Record<string, unknown>)[c.key]
    return typeof v === 'number' ? v : (c.quoted ? null : 0)
  }

  function Cell({ val, col, store }: { val: number | null; col: ColDef; store?: string }) {
    // ABSENT IS NOT ZERO (§58.9). Only a quoted column can be absent; every column this report
    // computes itself always has a figure, so the dash can never hide one of its own blanks.
    const absent = val === null || val === undefined
    const n = absent ? 0 : val
    const color = col.highlight
      ? n >= 0 ? 'var(--green)' : 'var(--red)'
      : col.red ? 'var(--red)' : undefined
    return (
      <td title={absent ? 'The books place no money at this store this month, so there is no net income to quote — this is not $0.00.' : undefined}
          style={{ textAlign: 'right', fontWeight: col.bold ? 700 : 400, color: absent ? 'var(--text3)' : color, fontSize: 12, padding: '8px 10px', borderBottom: '1px solid var(--border)' }}>
        {absent ? '—'
          : col.key === 'salary_total'
            ? <SalaryDrillLink period={period} store={store} label="Salary">{fmt(n)}</SalaryDrillLink>
            : fmt(n)}
      </td>
    )
  }

  function exportCSV() {
    const head = ['Store', 'Market', ...COLS.map(c => c.label)].join(',')
    const csvRows = rows.map(r => [
      `"${r.store}"`, `"${r.market}"`,
      ...COLS.map(c => (c.quoted
        ? (r[c.key as keyof StoreRow] === null || r[c.key as keyof StoreRow] === undefined
            ? '' : String(r[c.key as keyof StoreRow]))
        : r[c.key as keyof StoreRow]?.toString() || '0')),
    ].join(','))
    const a = document.createElement('a')
    a.href = 'data:text/csv,' + encodeURIComponent([head, ...csvRows].join('\n'))
    a.download = `gp-report-${period.replace(' ', '-')}.csv`
    a.click()
  }

  // WYSIWYG (§3c/§3d) — Send used to take the server report-key path (reportKey "gp", period only), so
  // notify/report_registry._gp re-queried view="store" for the WHOLE org: the market chips, the store
  // filter, the rep(s) picker and the By-Store/By-Rep toggle were all dropped. Excel · PDF · Print ·
  // Send now render from the SAME filtered rows the table is showing.
  const gpFilterDesc = () => [
    selMarkets.length && `markets: ${selMarkets.join(', ')}`,
    selStores.length && `stores: ${selStores.join(', ')}`,
    view === 'rep' && selReps.length && `reps: ${selReps.join(', ')}`,
    view === 'store' && !showLegs && 'commission legs collapsed',
  ].filter(Boolean).join(' · ')

  function buildPayload(): ExportPayload {
    const fd = gpFilterDesc()
    if (view === 'rep') {
      return {
        title: 'Gross Profit Report — By Rep',
        subtitle: `${period} · ${repRows.length}${repRows.length !== allRepRows.length ? ` of ${allRepRows.length}` : ''} reps${fd ? ` · ${fd}` : ''}`,
        filename: `gp-report-by-rep-${period.replace(/ /g, '-')}${fd ? '-filtered' : ''}`.toLowerCase(),
        sheets: [{ name: 'By Rep', rows: repRows, columns: [
          { header: 'Rep', get: (r: RepRow) => r.storeops_name || r.rep },
          { header: 'Store', get: (r: RepRow) => r.store || '' },
          { header: accLabel, get: (r: RepRow) => r.acc_gp, money: true },
          { header: 'Setup GP', get: (r: RepRow) => r.setup_gp, money: true },
          { header: 'Phone Sales', get: (r: RepRow) => r.phone_sales, money: true },
          { header: 'Plan GP', get: (r: RepRow) => r.plan_gp, money: true },
          { header: 'Comm Earned', get: (r: RepRow) => r.comm_earned, money: true },
        ] }],
      }
    }
    // WYSIWYG (§3c): the By-Store sheet follows the VISIBLE columns — so the 1st-Month / M2–M12 split
    // exports exactly as it is on screen (and stays out when the 🧩 toggle is collapsed). A second sheet
    // always carries the full per-source leg decomposition with its identity check, because that is the
    // number the owner asked to be able to check, and it must survive an export.
    const legSheet = {
      name: 'Commission received M1-M12',
      rows: [...legRows, { key: '_note', label: '', m1: 0, m2: 0, un: 0, tot: 0, ok: true }],
      columns: [
        { header: 'Source', get: (r: any) => r.key === '_note' ? '1st Month = received in the month the number activated · M2–M12 = received later for an already-activated number' : r.label },
        { header: 'Splits on', get: (r: any) => r.key === '_note' ? '' : (legSourceHow[r.key] || '') },
        { header: '1st Month', get: (r: any) => r.key === '_note' ? null : r.m1, money: true },
        { header: 'M2-M12', get: (r: any) => r.key === '_note' ? null : r.m2, money: true },
        { header: 'Unsplit', get: (r: any) => r.key === '_note' ? null : r.un, money: true },
        { header: 'Total (unchanged)', get: (r: any) => r.key === '_note' ? null : r.tot, money: true },
        { header: 'Parts add back?', get: (r: any) => r.key === '_note' ? '' : (r.ok ? 'yes' : 'NO — report this') },
      ] as ExportColumn[],
    }
    // ONE COLUMN PER MONTH-OF-LIFE, always exported (owner report 2026-09-21). Like the leg sheet
    // above, this rides regardless of the on-screen toggle, because the per-rung comparison is the
    // number the owner asked to be able to check. Rungs come from the server's list, so an M7 — or
    // an Unlabelled bucket — is a column here the day it exists.
    const monthSheet = monthKeys.length ? [{
      name: 'Commission by month-of-life',
      rows: ([['received', commSrc?.received], ['earned', commSrc?.earned]] as any[])
        .filter(([, b]) => !!b)
        .map(([key, b]: any) => ({ key, label: b.basis_label || key, booked: key === commBasisKey,
                                   months: b.months || {}, total: b.total || 0 })),
      columns: [
        { header: 'Basis', get: (r: any) => r.label + (r.booked ? ' (booked)' : '') },
        ...monthKeys.map(k => ({ header: monthLabels[k] || k,
                                 get: (r: any) => r.months[k] ?? 0, money: true })),
        { header: 'Total', get: (r: any) => r.total, money: true },
      ] as ExportColumn[],
    }] : []
    return {
      title: 'Gross Profit Report',
      subtitle: `${period} · ${rows.length}${rows.length !== allRows.length ? ` of ${allRows.length}` : ''} stores · net ${fmt(totals.net_profit || 0)} · commission ${fmt(totals.comm || 0)} = 1st month ${fmt(totals.comm_m1 || 0)} + M2–M12 ${fmt(totals.comm_m2_12 || 0)}${(totals.comm_unsplit || 0) ? ` + unsplit ${fmt(totals.comm_unsplit)}` : ''}${fd ? ` · ${fd}` : ''}`,
      filename: `gp-report-${period.replace(/ /g, '-')}${fd ? '-filtered' : ''}`.toLowerCase(),
      sheets: [{ name: 'By Store', rows, columns: [
        { header: 'Store', get: (r: StoreRow) => r.store },
        { header: 'Market', get: (r: StoreRow) => r.market || '' },
        ...COLS.map(c => ({ header: c.label, get: (r: StoreRow) => r[c.key as keyof StoreRow], money: true } as ExportColumn)),
      ] }, legSheet, ...monthSheet],
    }
  }

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 20 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>Gross Profit Report</h1>
          <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0' }}>
            {/* THE BOOKS' FIGURE LEADS (§ACCOUNT-10). It is the one the P&L report and the Account
                module show, so the header of this page may not open with a different answer to the
                same word. Quoted from the server, never summed here. A caller without the finance
                grant sees no books figure at all (§CORE-80) and the GP-basis one is NAMED. */}
            {period} · {rows.length} stores{niPl !== null ? <> · Net income (books): <strong style={{ color: niPl >= 0 ? 'var(--green)' : 'var(--red)' }}>{fmt(niPl)}</strong></> : null}
            {' '}· GP-basis profit: <strong style={{ color: totals.net_profit >= 0 ? 'var(--green)' : 'var(--red)' }}>{fmt(totals.net_profit || 0)}</strong>
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          {/* RULE FIVE (§3d) shared filter bar — the SAME control and the SAME option source the
              P&L and the Account module use (§58.10). It replaced this page's own market toggles
              and a store select built from its own rows: three reports offered three different
              store lists for one tenant, and the one that could not name a store with no money
              this month was the P&L. Period comes from the section switcher; reps have their own
              picker in the By-Rep view below. */}
          <StandardFilterBar value={filt} onChange={onFilt} show={{ period: false, reps: false }}
            periodMode="none" cascadeStores={cascadeStores}
            marketOptions={(fopts.markets && fopts.markets.length) ? fopts.markets : markets} />
          <div style={{ display: 'flex', background: 'var(--surface2)', padding: 3, borderRadius: 8, gap: 3 }}>
            {(['store', 'rep'] as const).map(v => (
              <button key={v} onClick={() => setView(v)} className="btn" style={{
                background: view === v ? 'var(--c-bg-ffffff)' : 'transparent',
                color: view === v ? 'var(--accent)' : 'var(--text2)',
                fontSize: 13, boxShadow: view === v ? '0 1px 3px rgba(0,0,0,0.1)' : 'none',
              }}>
                {v === 'store' ? '🏪 By Store' : '👤 By Rep'}
              </button>
            ))}
          </div>
          {/* RULE FIVE rep(s) multi — meaningful only in the By-Rep view (store rows carry no rep). */}
          {view === 'rep' && repOpts.length > 0 && (
            <EntityPicker multi options={repOpts} value={selReps} onChange={setSelReps} placeholder="Reps…" width={170} ariaLabel="Filter by rep" />
          )}
          {view === 'store' && (
            <button className="btn btn-secondary" onClick={() => setShowLegs(v => !v)}
              title="Split the Commission column into 1st-month and M2–M12 legs"
              style={{ fontSize: 12, background: showLegs ? 'var(--accent)' : undefined, color: showLegs ? 'var(--c-fg-ffffff)' : undefined }}>
              🧩 Legs
            </button>
          )}
          {/* Owner report 2026-09-21: "display each months commission in separate column so we see
              what is going on". One column per rung the feed carries — M1, M2, M3 … and Unlabelled —
              not a fixed six or twelve. Disabled, with the reason said out loud, when this period's
              Commission column carries no month-of-life at all. */}
          {view === 'store' && (
            <button className="btn btn-secondary" onClick={() => setShowMonths(v => !v)}
              disabled={!MONTH_COLS.length}
              title={MONTH_COLS.length
                ? `One column per month-of-life: ${monthKeys.map(k => monthLabels[k] || k).join(', ')}`
                : 'No month-of-life on this period’s Commission column yet'}
              style={{ fontSize: 12, background: showMonths ? 'var(--accent)' : undefined, color: showMonths ? 'var(--c-fg-ffffff)' : undefined }}>
              📅 Months
            </button>
          )}
          <button className="btn btn-secondary" onClick={exportCSV}>📥 CSV</button>
          <ExportButtons payload={buildPayload} compact />
          <SendReportButton exportPayload={buildPayload} title={view === 'rep' ? 'Gross Profit Report — By Rep' : 'Gross Profit Report'} compact />
        </div>
      </div>

      {/* Summary cards. The two commission-leg tiles (owner 2026-08-04) sit alongside the originals —
          nothing was removed, and they decompose the Commission column, not Total Revenue.

          THE HEADER RECONCILES (owner 2026-09-12, "the numbers are totally off"). Net profit is
          revenue LESS phone cost, rep pay and store expenses. Phone cost was the one subtraction with
          no tile, so a reader adding up what was on screen landed 90,009.33 away from the stated net
          profit for August 2026 and reasonably concluded the report was wrong. It was not wrong — it
          was incomplete, which reads the same and costs more trust. The red tiles are now exactly the
          terms that subtract, so the row can be checked by eye. */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(168px, 1fr))', gap: 12, marginBottom: 20 }}>
        {([
          { label: 'Total Revenue', key: 'total_rev', icon: '💰' },
          { label: '1st Month Commission', key: 'comm_m1', icon: '①', sub: 'received in the activation month' },
          { label: 'M2–M12 Commission', key: 'comm_m2_12', icon: '🔁', sub: 'received for an already-active number' },
          { label: 'Phone Cost', key: 'net_phone_cost', icon: '📱', red: true, sub: 'net of rebates and reimbursement' },
          { label: 'Rep Incentives', key: 'rep_pay', icon: '👥', red: true },
          { label: 'Store Expenses', key: 'exp_total', icon: '🏪', red: true },
          { label: 'of which Salary', key: 'salary_total', icon: '💵', red: true, sub: 'click for the people in it' },
          { label: 'GP-basis profit', key: 'net_profit', icon: '📊', highlight: true,
            sub: 'not net income — this report books no device cost' },
        ] as { label: string; key: string; icon: string; sub?: string; red?: boolean; highlight?: boolean }[])
        .map(({ label, key, icon, sub, red, highlight }) => {
          const val = gpTile(key)
          // ABSENT IS NOT ZERO (§CORE-17.3i): the salary tile is blank, not $0.00, when the company
          // has never told us which of its expense rows are payroll — a zero there would say nobody
          // was paid anywhere.
          const tileAbsent = key === 'salary_total'
            && (data?.totals as { salary_total?: number | null } | undefined)?.salary_total == null
          return (
          <div key={label} className="card">
            <div style={{ fontSize: 22 }}>{icon}</div>
            <div style={{ fontSize: 20, fontWeight: 700, marginTop: 8,
              color: highlight ? (val >= 0 ? 'var(--green)' : 'var(--red)') : red ? 'var(--red)' : 'var(--accent)' }}>
              {tileAbsent ? '—'
                : key === 'salary_total'
                  ? <SalaryDrillLink period={period} label="Salary"
                      /* ★ THE TILE'S OWN STORES ★ (§STOREOPS-21.7) — `totals` is this page's fold of
                         the ROWS ON SCREEN, so the tile is already narrowed by the market/store
                         filter; asking the drill about nothing answered for the whole estate while
                         the tile showed one market. The same selection `rows` is, so the figure and
                         its breakdown are one question. */
                      stores={rows.map(r => String(r.store || '')).filter(Boolean)}>
                      {fmt(val || 0)}
                    </SalaryDrillLink>
                  : fmt(val || 0)}
            </div>
            <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 2 }}>{label}</div>
            {sub && <div style={{ fontSize: 10, color: 'var(--text3)', marginTop: 2, lineHeight: 1.3 }}>{sub}</div>}
            <DrillTileLinks drills={gpDrill.dl(key, 'rows behind this')} open={gpDrill.open} onToggle={gpDrill.toggle} />
          </div>
          )
        })}
      </div>
      {gpDrill.panel && <DrillDownPanel panel={gpDrill.panel} extraColumns={GP_DRILL_COLUMNS} />}
      {/* ── THE SAME EXPENSES, ON THE P&L'S BASIS (owner 2026-12-09 "Make it exact") ─────────────
          The tiles above are this page's own fold of the rows ON SCREEN, which is what makes them
          answer the filter. That fold cannot hold a dollar that belongs to no store, and the Store
          Expenses tile is the expense SHEET, so neither can be compared with the statement.
          The server publishes the figure that can be, with every term it is made of, and it is
          QUOTED here — never re-derived by summing the parts, which is how the per-store columns
          lose the lines the books place at no store in the first place. Company-wide and
          unfiltered, and it says so, because the server's totals are not re-folded after scoping. */}
      {plBasis != null && (
        <div className="card" style={{ marginBottom: 20, padding: 14 }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', gap: 10 }}>
            <span style={{ fontSize: 13, color: 'var(--text3)' }}>
              Expenses on the P&amp;L&apos;s basis (company-wide, unfiltered)
            </span>
            <strong style={{ fontSize: 18, color: 'var(--red)' }}>{fmt(plBasis)}</strong>
          </div>
          {plTerms.length > 0 && (
            <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 6 }}>
              {plTerms.map(([k, v], i) => (
                <span key={k}>
                  {i > 0 ? ' + ' : ''}{PL_BASIS_TERM_LABELS[k] || k} {fmt(v)}
                </span>
              ))}
            </div>
          )}
          {plNote && (
            <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 6, lineHeight: 1.45 }}>
              {plNote}
            </div>
          )}
        </div>
      )}

      {/* ── WHAT THE NET PROFIT COLUMN RESTS ON (§58.8, owner report 2026-12-09) ────────────────
          The owner compared this report's net profit with the P&L's and found them far apart. Two
          facts made that possible and neither was on the screen: this figure is not net income (it
          carries no device cost, no distributor fees, no expense the sheet does not hold), and
          revenue the org's declaration does not place is still counted in Total Rev, so it reaches
          Net Profit with no cost against it. Both are QUOTED from the server's own totals — the
          figure and its caveat are one fold, never two. A month where everything is placed still
          renders, saying so, because "nothing unplaced" is an answer worth reading. */}
      {npBasis !== '' && (
        <div className="card" style={{
          marginBottom: 20, padding: 14,
          border: npHasHole ? '1px solid var(--c-bg-fde047)' : '1px solid var(--border)',
          background: npHasHole ? 'var(--c-bg-fffbeb)' : undefined,
        }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', gap: 10 }}>
            <span style={{ fontSize: 13, fontWeight: 700, color: npHasHole ? 'var(--c-fg-92400e)' : 'var(--text3)' }}>
              {npHasHole
                ? 'Net Profit rests on revenue nothing classified'
                : 'Net Profit: every dollar was placed in a money column'}
            </span>
            {npUnclassified != null && npUnclassified !== 0 && (
              <>
                <strong style={{ fontSize: 18, color: 'var(--red)' }}>{fmt(npUnclassified)}</strong>
                {/* SIGN-AWARE: an undeclared clawback type is money that makes the figure TOO LOW,
                    and "overstated by -500.00" is two errors that cancel only for the reader. */}
                <span style={{ fontSize: 12, color: 'var(--text3)' }}>
                  so Net Profit is {npUnclassified < 0 ? 'understated' : 'overstated'} by{' '}
                  {fmt(Math.abs(npUnclassified))}
                </span>
              </>
            )}
          </div>
          {npProducers.length > 0 && (
            <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 6 }}>
              {npProducers.map(([k, v], i) => (
                <span key={k}>
                  {i > 0 ? ' + ' : ''}{NP_PRODUCER_LABELS[k] || k} {fmt(v)}
                </span>
              ))}
            </div>
          )}
          {Math.abs(npReconDiff) >= 0.01 && (
            <div style={{ fontSize: 12, color: 'var(--red)', marginTop: 6 }}>
              Those add to {fmt(npRecon.decided_by_this_engine || 0)}, which is{' '}
              {fmt(Math.abs(npReconDiff))} {npReconDiff > 0 ? 'more than' : 'less than'} the store
              rows carry — stated rather than absorbed.
            </div>
          )}
          {(npNoStore.rows || 0) > 0 && (
            <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 6 }}>
              A further {fmt(npNoStore.amount || 0)} over {npNoStore.rows} pay row(s) reached no
              column at all, because the feed carried no store for them. That money is in none of
              the figures above.
            </div>
          )}
          {npUnplaced.length > 0 && (
            <div style={{ marginTop: 8 }}>
              <table style={{ fontSize: 12, borderCollapse: 'collapse', minWidth: 420 }}>
                <thead>
                  <tr style={{ color: 'var(--text3)', textAlign: 'left' }}>
                    <th style={{ padding: '3px 10px 3px 0' }}>Payment type nothing places</th>
                    <th style={{ padding: '3px 10px 3px 0', textAlign: 'right' }}>Amount</th>
                    <th style={{ padding: '3px 10px 3px 0', textAlign: 'right' }}>Rows</th>
                    <th style={{ padding: '3px 0' }}>Why it is unplaced</th>
                  </tr>
                </thead>
                <tbody>
                  {npUnplaced.map(t => (
                    <tr key={t.payment_type} style={{ borderTop: '1px solid var(--border)' }}>
                      <td style={{ padding: '3px 10px 3px 0', fontWeight: 600 }}>{t.payment_type || '(blank)'}</td>
                      <td style={{ padding: '3px 10px 3px 0', textAlign: 'right' }}>{fmt(t.amount)}</td>
                      <td style={{ padding: '3px 10px 3px 0', textAlign: 'right' }}>{t.rows}</td>
                      <td style={{ padding: '3px 0', color: 'var(--text3)' }}>{t.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {/* NO DATABASE NAME IN RENDERED COPY (§19.38 — the infra-names lock caught the
                  first draft naming the table here). The reader needs to know WHERE the answer
                  is given, which is the payment-category declaration, not what it is stored in. */}
              <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 5 }}>
                A payment type is placed by this company&apos;s own payment-category declaration.
                The carrier respells these names each quarter, so a declaration made once goes
                stale silently — which is why they are listed here with their dollars rather than
                only counted.
              </div>
            </div>
          )}
          {npNote && (
            <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 8, lineHeight: 1.45 }}>
              {npNote}
            </div>
          )}
          <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 6, lineHeight: 1.45 }}>
            <strong>Basis.</strong> {npBasis}
          </div>
        </div>
      )}

      {/* ONE NET INCOME ON EVERY SCREEN (§58.9). The books' figure first, because that is the one
          the P&L report and the Account module show, then this report's own gross-profit figure and
          the gap between them — all three QUOTED from the server's fold, so this page cannot become
          a fourth answer. */}
      {niNote !== '' && (
        <div className="card" style={{ marginBottom: 20, padding: 14, border: '1px solid var(--border)' }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', gap: 14 }}>
            <span style={{ fontSize: 13, fontWeight: 700, color: 'var(--text3)' }}>
              Net income vs net profit — the same two questions on every screen
            </span>
            {niPl !== null ? (
              <>
                <span style={{ fontSize: 12, color: 'var(--text3)' }}>
                  Net income (the books, P&amp;L and Account module)
                  {' '}<strong style={{ fontSize: 17, color: niPl >= 0 ? 'var(--green)' : 'var(--red)' }}>{fmt(niPl)}</strong>
                </span>
                {niGp !== null && (
                  <span style={{ fontSize: 12, color: 'var(--text3)' }}>
                    Net profit (this report, gross-profit basis)
                    {' '}<strong style={{ fontSize: 17 }}>{fmt(niGp)}</strong>
                  </span>
                )}
                {niDiff !== null && (
                  <span style={{ fontSize: 12, color: 'var(--text3)' }}>
                    Difference <strong style={{ fontSize: 15 }}>{fmt(niDiff)}</strong>
                  </span>
                )}
              </>
            ) : (
              <span style={{ fontSize: 12, color: 'var(--c-fg-92400e)' }}>
                The books have no net income for this month yet
              </span>
            )}
            {niBasis.pl_computed_at && (
              <span style={{ fontSize: 11, color: 'var(--text3)' }}>
                books computed {String(niBasis.pl_computed_at).slice(0, 19).replace('T', ' ')} UTC
              </span>
            )}
            {/* HOW COMPLETE THAT FIGURE IS — the statement's own verdict, quoted (§ACCOUNT-10). A
                month whose cost feed stopped before its revenue feed is not a finished month, and
                before this the screen could not tell the reader apart from one that was. */}
            {niComplete !== '' && niComplete !== 'complete' && (
              <span style={{ fontSize: 11, fontWeight: 700, padding: '2px 8px', borderRadius: 10,
                background: 'var(--c-bg-fffbeb)', color: 'var(--c-fg-92400e)',
                border: '1px solid var(--c-bg-fde047)' }}>
                {niComplete === 'incomplete'
                  ? `figures incomplete — ${niShort.length} line(s) short`
                  : niComplete === 'not_measured'
                    ? 'completeness not measured'
                    : 'completeness not stated — recompute'}
              </span>
            )}
          </div>
          {niMissing.length > 0 && (
            <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 6 }}>
              {niMissing.length} store(s) on this report have no statement for this month, so their
              Net income cell is blank rather than $0.00: {niMissing.slice(0, 3).join(', ')}
              {niMissing.length > 3 ? ' …' : ''}
            </div>
          )}
          <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 8, lineHeight: 1.45 }}>
            {niNote}
          </div>
        </div>
      )}

      {/* THE RESIDUAL MONTH SAYS WHEN IT WAS PULLED (§19.28b). Rendered whenever the server sent a
          note, including the reassuring one, because "this month is whole" is an answer worth
          reading on a figure that has been wrong for three months without saying so. */}
      {miNote !== '' && (
        <div className="card" style={{
          marginBottom: 20, padding: 14,
          border: miProvisional ? '1px solid var(--c-bg-fde047)' : '1px solid var(--border)',
          background: miProvisional ? 'var(--c-bg-fffbeb)' : undefined,
        }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', gap: 10 }}>
            <span style={{ fontSize: 13, fontWeight: 700, color: miProvisional ? 'var(--c-fg-92400e)' : 'var(--text3)' }}>
              {miProvisional
                ? 'MI residual is PROVISIONAL — this month was pulled before it ended'
                : 'MI residual: what this figure rests on'}
            </span>
            {miProvisional && (miVin.days_short || 0) > 0 && (
              <>
                <strong style={{ fontSize: 18, color: 'var(--red)' }}>
                  {miVin.days_short} day(s) short
                </strong>
                <span style={{ fontSize: 12, color: 'var(--text3)' }}>
                  pulled {miVin.as_of} of a month ending {miVin.period_last_day}
                </span>
              </>
            )}
          </div>
          {miProvisional && (miVin.rows || 0) > 0 && (
            <div style={{ fontSize: 12, color: 'var(--red)', marginTop: 6 }}>
              Only {miVin.rows_with_a_payout} of {miVin.rows} subscriber rows carry a payout — the
              rest had not been evaluated when the report was pulled, so this figure is understated.
              Re-pulling the month from the carrier is what corrects it.
            </div>
          )}
          {miProducers.length > 0 && (
            <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 6 }}>
              {miProducers.map(([k, v], i) => (
                <span key={k}>
                  {i > 0 ? ' + ' : ''}{MI_PRODUCER_LABELS[k] || k} {fmt(v)}
                </span>
              ))}
            </div>
          )}
          <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 8, lineHeight: 1.45 }}>
            {miNote}
          </div>
        </div>
      )}

      {/* GP bucket transparency (owner 2026-07-24: "'Other' does not detail any information"). Shows the
          departments currently landing in the 'Other' bucket — how many lines + $ — with a link to map
          them into the right GP bucket. Fed by the /gp response's unmapped_departments. */}
      {!loading && (data.unmapped_departments?.length > 0) && (
        <div className="card" style={{ padding: '12px 14px', marginBottom: 20, border: '1px solid var(--c-bg-fde047)', background: 'var(--c-bg-fffbeb)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--c-fg-92400e)' }}>
              🗂️ &ldquo;Other&rdquo; GP breakdown — {data.unmapped_departments.length} department(s) are unclassified
            </div>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <a href="/commcalc/gp-category-map" style={{ fontSize: 12, fontWeight: 600, color: 'var(--accent)' }}>Map them → (GP Category Map)</a>
              <button className="btn btn-secondary" style={{ fontSize: 12, padding: '2px 10px' }} onClick={() => setShowComp(s => !s)}>{showComp ? 'Hide' : 'Show'} detail</button>
            </div>
          </div>
          <div style={{ fontSize: 11, color: 'var(--c-fg-92400e)', marginTop: 4 }}>
            These departments&apos; sales roll into the single &ldquo;Other&rdquo; column. Assign each to Accessory / Device / Plan (or exclude) on the GP Category Map so the report details them properly.
          </div>
          {/* ⑦ (Gate-1 follow-up 2026-07-25): this breakdown counts only COUNTABLE sale lines — the same
              voided / Return / unattributed skip rules the shared sales aggregation uses — so its $ ties out
              to the Sales Report instead of quietly including voided + returned lines. What was skipped is
              stated here rather than hidden; the GP money columns above still count every line. */}
          {(data.bucket_composition_excluded?.total?.lines > 0) && (
            <div style={{ fontSize: 11, color: 'var(--c-fg-92400e)', marginTop: 4, opacity: 0.9 }}>
              Counts exclude {data.bucket_composition_excluded.total.lines} non-countable line(s) —{' '}
              {data.bucket_composition_excluded.voided?.lines || 0} voided ·{' '}
              {data.bucket_composition_excluded.return?.lines || 0} return ·{' '}
              {data.bucket_composition_excluded.unattributed?.lines || 0} unattributed (no rep/admin) —
              worth {fmt(data.bucket_composition_excluded.total.ext_price || 0)} ext price /{' '}
              {fmt(data.bucket_composition_excluded.total.gp || 0)} GP. The GP columns above still include them.
            </div>
          )}
          {showComp && (
            <div className="table-wrapper" style={{ marginTop: 10 }}>
              <table style={{ borderCollapse: 'collapse', width: '100%' }}>
                <thead>
                  <tr style={{ fontSize: 11, color: 'var(--text3)', textAlign: 'left' }}>
                    <th style={{ padding: '3px 8px' }}>Department</th>
                    <th style={{ padding: '3px 8px', textAlign: 'right' }}>Lines</th>
                    <th style={{ padding: '3px 8px', textAlign: 'right' }}>Ext Price</th>
                    <th style={{ padding: '3px 8px', textAlign: 'right' }}>GP</th>
                    <th style={{ padding: '3px 8px', textAlign: 'right' }} title="Voided / Return / unattributed lines — excluded from the counts on the left, shown so nothing is hidden">Excluded</th>
                  </tr>
                </thead>
                <tbody>
                  {data.unmapped_departments.map((d: any) => (
                    <tr key={d.department} style={{ fontSize: 12, borderTop: '1px solid var(--border)' }}>
                      <td style={{ padding: '3px 8px' }}>{d.department}</td>
                      <td style={{ padding: '3px 8px', textAlign: 'right' }}>{d.lines}</td>
                      <td style={{ padding: '3px 8px', textAlign: 'right' }}>{fmt(d.ext_price || 0)}</td>
                      <td style={{ padding: '3px 8px', textAlign: 'right' }}>{fmt(d.gp || 0)}</td>
                      <td style={{ padding: '3px 8px', textAlign: 'right', color: 'var(--text3)' }}>
                        {d.excluded_lines ? `${d.excluded_lines} · ${fmt(d.excluded_ext_price || 0)}` : '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}


      {/* ── COMMISSION BY MONTH-OF-LIFE, BOTH BASES (owner report 2026-09-21) ──────────────────
          "the m2-m6 commission is 375% of the mrc considering 75% each for 5 months the numbers
           still dont match … research where this is going wrong and display each months commission
           in separate column so we see what is going on".

          Two rows over the same rungs: what the commission SHEET says was EARNED at activation, and
          what the cash rows say was RECEIVED. They are different money on purpose — the money column
          on this report is whichever basis the org BOOKS — and putting them one above the other is
          what makes the gap readable. A rung where RECEIVED is far below EARNED is the finding; a
          rung above the schedule's last month existing at all is also a finding. Neither can hide,
          because the rungs come from the data. */}
      {!loading && view === 'store' && monthKeys.length > 0 && (
        <div className="card" style={{ padding: '12px 14px', marginBottom: 20 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' }}>
            <div style={{ fontSize: 13, fontWeight: 700 }}>📅 Commission by month-of-life — each month its own column</div>
            <button className="btn btn-secondary" onClick={() => setShowMonths(v => !v)}
              style={{ fontSize: 11, background: showMonths ? 'var(--accent)' : undefined, color: showMonths ? 'var(--c-fg-ffffff)' : undefined }}>
              {showMonths ? 'Hide' : 'Show'} these columns per store
            </button>
          </div>
          <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 4, lineHeight: 1.5 }}>
            <b>Earned</b> = what the commission sheet states at activation. <b>Received</b> = what the cash rows
            state arrived this period. This report&apos;s Commission column carries the <b>{commBasisLabel || 'booked'}</b> basis,
            so the other row is shown for comparison and adds nothing. The rungs below are the ones this
            period&apos;s data actually carries — no fixed six, no fixed twelve.
          </div>
          <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 6, lineHeight: 1.5 }}>
            ⓘ Comparing this period&apos;s trailing total to this period&apos;s M1 is <b>not</b> a test of the contract:
            each rung here arrives from a different activation cohort, so the ratio moves with cohort size on its own.
            Read a rung against the <b>same rung&apos;s</b> earned figure instead.
          </div>
          <div className="table-wrapper" style={{ marginTop: 10 }}>
            <table style={{ borderCollapse: 'collapse', width: '100%' }}>
              <thead>
                <tr style={{ fontSize: 11, color: 'var(--text3)', textAlign: 'left' }}>
                  <th style={{ padding: '4px 8px' }}>Basis</th>
                  {monthKeys.map(k => (
                    <th key={k} style={{ padding: '4px 8px', textAlign: 'right',
                                         color: k === unknownKey ? 'var(--c-fg-b45309)' : undefined }}>
                      {monthLabels[k] || k}
                    </th>
                  ))}
                  <th style={{ padding: '4px 8px', textAlign: 'right' }}>Total</th>
                </tr>
              </thead>
              <tbody>
                {([['received', commSrc?.received], ['earned', commSrc?.earned]] as const)
                  .filter(([, b]) => !!b)
                  .map(([key, b]: any) => (
                  <tr key={key} style={{ fontSize: 12, borderTop: '1px solid var(--border)',
                                         fontWeight: key === commBasisKey ? 700 : 400 }}>
                    <td style={{ padding: '4px 8px' }}>
                      {b.basis_label || key}
                      {key === commBasisKey && <span style={{ fontSize: 10, color: 'var(--accent)', marginLeft: 6 }}>· booked</span>}
                    </td>
                    {monthKeys.map(k => (
                      <td key={k} style={{ padding: '4px 8px', textAlign: 'right',
                                           color: k === unknownKey && (b.months || {})[k] ? 'var(--c-fg-b45309)' : undefined }}>
                        {(b.months || {})[k] ? fmt((b.months || {})[k]) : '—'}
                      </td>
                    ))}
                    <td style={{ padding: '4px 8px', textAlign: 'right', fontWeight: 700 }}>{fmt(b.total || 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {monthKeys.includes(unknownKey) && (
            <div style={{ fontSize: 11, color: 'var(--c-fg-b45309)', marginTop: 8, lineHeight: 1.5 }}>
              The <b>{monthLabels[unknownKey]}</b> column is money whose product label states no month-of-life. It is
              shown as itself — never folded into M1, never dropped.{' '}
              <a href="/commcalc/commission-legs" style={{ fontWeight: 600, color: 'var(--accent)' }}>Map those labels →</a>
            </div>
          )}
        </div>
      )}

      {/* ── COMMISSION LEGS (owner directive 2026-08-04) ────────────────────────────────────────
          "1st Month commission which is paid the same month of the activation and the other is
           M2-M12 commission, any commission received for an activated number after the activated
           month will be in this category."
          This card is a DECOMPOSITION of the four commission columns already on this report — every
          row's three parts add back to the column total shown on the right, and the page says so
          rather than asking anyone to take it on trust. */}
      {!loading && view === 'store' && (
        <div className="card" style={{ padding: '12px 14px', marginBottom: 20 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8, flexWrap: 'wrap' }}>
            {/* Renamed per owner directive 2026-09-03: "Commission legs" -> "Commission received over M1-M12". */}
            <div style={{ fontSize: 13, fontWeight: 700 }}>🧩 Commission received over M1-M12</div>
            <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
              <a href="/commcalc/commission-legs" style={{ fontSize: 12, fontWeight: 600, color: 'var(--accent)' }}>Map a label&apos;s leg →</a>
              <a href="/commcalc/commission-ledger" style={{ fontSize: 12, color: 'var(--text3)' }}>same split on the Commission Ledger →</a>
            </div>
          </div>
          <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 4, lineHeight: 1.5 }}>
            <b>1st Month</b> = commission received in the SAME month the number activated. <b>M2–M12</b> = commission
            received for a number that activated in an earlier month. Each row below adds back to its own column on
            this report — this splits the money, it never adds any.
          </div>
          {!legOk && (
            <div style={{ fontSize: 12, color: 'var(--red)', marginTop: 6, fontWeight: 600 }}>
              ⚠ A row&apos;s parts do not add back to its total — treat this split as unreliable and report it.
            </div>
          )}
          <div className="table-wrapper" style={{ marginTop: 10 }}>
            <table style={{ borderCollapse: 'collapse', width: '100%' }}>
              <thead>
                <tr style={{ fontSize: 11, color: 'var(--text3)', textAlign: 'left' }}>
                  <th style={{ padding: '4px 8px' }}>Money</th>
                  <th style={{ padding: '4px 8px' }}>What decides the leg</th>
                  <th style={{ padding: '4px 8px', textAlign: 'right' }}>1st Month</th>
                  <th style={{ padding: '4px 8px', textAlign: 'right' }}>M2–M12</th>
                  <th style={{ padding: '4px 8px', textAlign: 'right' }}>Unsplit</th>
                  <th style={{ padding: '4px 8px', textAlign: 'right' }}>Total</th>
                  <th style={{ padding: '4px 8px', textAlign: 'right' }}>M2–M12 share</th>
                </tr>
              </thead>
              <tbody>
                {legRows.map(l => (
                  <tr key={l.key} style={{ fontSize: 12, borderTop: '1px solid var(--border)' }}>
                    <td style={{ padding: '4px 8px', fontWeight: 600 }}>{l.label}</td>
                    <td style={{ padding: '4px 8px', color: 'var(--text3)', fontSize: 11 }}>{legSourceHow[l.key] || '—'}</td>
                    <td style={{ padding: '4px 8px', textAlign: 'right' }}>{fmt(l.m1)}</td>
                    <td style={{ padding: '4px 8px', textAlign: 'right' }}>{fmt(l.m2)}</td>
                    <td style={{ padding: '4px 8px', textAlign: 'right', color: l.un ? 'var(--c-fg-b45309)' : 'var(--text3)' }}>{l.un ? fmt(l.un) : '—'}</td>
                    <td style={{ padding: '4px 8px', textAlign: 'right', fontWeight: 700 }}>{fmt(l.tot)}</td>
                    <td style={{ padding: '4px 8px', textAlign: 'right', color: 'var(--text3)' }}>
                      {l.tot ? `${Math.round(l.m2 / l.tot * 1000) / 10}%` : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {(totals.comm_unsplit || 0) !== 0 && (commUnsplitFields.length ? (
            <div style={{ fontSize: 11, color: 'var(--c-fg-b45309)', marginTop: 8, lineHeight: 1.5 }}>
              {fmt(totals.comm_unsplit)} of Commission sits outside both legs: it is{' '}
              {commUnsplitFields.map(f => f.replace(/_/g, ' ')).join(', ')} on the master-agent export
              {commUnsplitWhy ? ` — ${commUnsplitWhy}` : ''}. It is still counted in the Commission total on the
              right; it is simply not 1st-month commission, so <b>1st Month here is what the carrier portal states
              as Commissions Paid</b>. Nothing was guessed and nothing was dropped.
            </div>
          ) : (
            <div style={{ fontSize: 11, color: 'var(--c-fg-b45309)', marginTop: 8, lineHeight: 1.5 }}>
              {fmt(totals.comm_unsplit)} of Commission could not be attributed to a leg — those carrier labels never
              state a month-of-life. Nothing was guessed. Assign them on{' '}
              <a href="/commcalc/commission-legs" style={{ fontWeight: 600, color: 'var(--accent)' }}>Commission received over M1-M12</a>{' '}
              and they move into one of the two columns.
            </div>
          ))}
          {legCfg?.resolved_from && (
            <div style={{ fontSize: 10, color: 'var(--text3)', marginTop: 6 }}>
              Rules in use: {legCfg.resolved_from.replace(/_/g, ' ')}
              {legCfg.label_overrides ? ` · ${legCfg.label_overrides} label override(s)` : ''}
              {legCfg.mi_split_by_activation === false ? ' · residual split off' : ''}
            </div>
          )}
        </div>
      )}

      {/* ── COMMISSION-LEG TREND (owner: "trend alignment with the 3MR and 6MR") ────────────────
          Two series over the last 12 months: money received in the activation month vs money received
          later for already-activated numbers. The optional ladder table underneath breaks the SAME
          money down by the leg's month-of-life — M2/M3 are what 3-month retention pays, M4–M6 the
          6-month tail — which is the alignment the owner asked to be able to see. */}
      {legTrend?.company?.length > 1 && view === 'store' && (
        <div className="card" style={{ padding: '12px 12px 6px', marginBottom: 20 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8, flexWrap: 'wrap', paddingLeft: 6 }}>
            <div style={{ fontSize: 13, fontWeight: 600 }}>
              📈 Commission by leg — last {legTrend.company.length} months{selMarkets.length ? ` · ${selMarkets.join(', ')}` : ' · all stores'}
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <button className="btn btn-secondary" style={{ fontSize: 11, padding: '2px 10px' }} onClick={() => setLegLadder(v => !v)}>
                {legLadder ? 'Hide' : 'Show'} month-of-life ladder (3MR / 6MR)
              </button>
              {/* 🏪 the owner's ask of 2026-10-15 — the same rungs, PER STORE, months side by side */}
              <button className="btn btn-secondary" style={{ fontSize: 11, padding: '2px 10px',
                background: legStores ? 'var(--accent)' : undefined, color: legStores ? 'var(--c-fg-ffffff)' : undefined }}
                title="One row per store, one column per month — which store's trailing legs are running down, and in which rung"
                onClick={() => setLegStores(v => !v)}>
                🏪 {legStores ? 'Hide' : 'Per store'}
              </button>
            </div>
          </div>
          <div style={{ fontSize: 11, color: 'var(--text3)', padding: '2px 6px 6px', lineHeight: 1.5 }}>{legTrend.basis}</div>
          {(legTrend.notes || []).map((n: string) => (
            <div key={n} style={{ fontSize: 11, color: 'var(--c-fg-b45309)', padding: '0 6px 4px' }}>⚠ {n}</div>
          ))}
          <TrendChart data={legTrendData} height={220}
            series={[{ key: 'm1', name: '1st month', color: 'var(--c-fg-16a34a)', money: true },
                     { key: 'm2_12', name: 'M2–M12', color: 'var(--c-fg-2e75b6)', money: true },
                     ...((legTrend.company || []).some((c: any) => c.unsplit) ? [{ key: 'unsplit', name: 'Unsplit', color: 'var(--c-fg-f59e0b)', money: true, dashed: true }] : [])]} />
          {legLadder && (
            <div className="table-wrapper" style={{ marginTop: 6 }}>
              <div style={{ fontSize: 11, color: 'var(--text3)', padding: '0 6px 6px', lineHeight: 1.5 }}>
                {legTrend.retention_note}
              </div>
              <table style={{ borderCollapse: 'collapse', width: '100%' }}>
                <thead>
                  <tr style={{ fontSize: 11, color: 'var(--text3)', textAlign: 'right' }}>
                    <th style={{ padding: '3px 8px', textAlign: 'left' }}>Month received</th>
                    {(legTrend.ladder_months || []).map((m: number) => <th key={m} style={{ padding: '3px 8px' }}>M{m}</th>)}
                    {legTrend.has_unknown_leg && <th style={{ padding: '3px 8px' }}>Unsplit</th>}
                    <th style={{ padding: '3px 8px' }}>Total</th>
                    <th style={{ padding: '3px 8px' }} title="Share of that month's commission that came from already-activated numbers">M2–M12 %</th>
                    <th style={{ padding: '3px 8px' }} title="DLAR rep-average 3-month retention for that month, when the org has it">3MR</th>
                  </tr>
                </thead>
                <tbody>
                  {legTrend.company.map((c: any) => (
                    <tr key={c.period} style={{ fontSize: 12, borderTop: '1px solid var(--border)' }}>
                      <td style={{ padding: '3px 8px' }}>{shortPeriod(c.period)}</td>
                      {(legTrend.ladder_months || []).map((m: number) => (
                        <td key={m} style={{ padding: '3px 8px', textAlign: 'right', color: c.ladder?.[String(m)] ? 'inherit' : 'var(--text3)' }}>
                          {c.ladder?.[String(m)] ? fmt(c.ladder[String(m)]) : '·'}
                        </td>
                      ))}
                      {legTrend.has_unknown_leg && (
                        <td style={{ padding: '3px 8px', textAlign: 'right', color: 'var(--c-fg-b45309)' }}>{c.ladder?.unknown ? fmt(c.ladder.unknown) : '·'}</td>
                      )}
                      <td style={{ padding: '3px 8px', textAlign: 'right', fontWeight: 700 }}>{fmt(c.total)}</td>
                      <td style={{ padding: '3px 8px', textAlign: 'right' }}>{c.total ? `${c.m2_12_pct}%` : '—'}</td>
                      <td style={{ padding: '3px 8px', textAlign: 'right', color: 'var(--text3)' }}>{c.tmr3 != null ? `${c.tmr3}%` : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {/* ── 🏪 PER-STORE, MONTHS SIDE BY SIDE (owner ask 2026-10-15, index §COMMCALC-12) ──────
              One row per store, one column per month, the rung detail one click away. The server
              pivots the SAME money this card already charts — nothing here computes a dollar, a
              rung, a delta or a verdict, so the grid and the chart can never disagree. */}
          {legStores && (
            <div style={{ marginTop: 8, borderTop: '1px solid var(--border)', paddingTop: 8 }}>
              {!legStoreTrend && (
                <div style={{ fontSize: 12, color: 'var(--text3)', padding: '4px 6px' }}>Loading the per-store grid…</div>
              )}
              {legStoreTrend && (
                <>
                  <div style={{ fontSize: 11, color: 'var(--text3)', padding: '0 6px 6px', lineHeight: 1.5 }}>
                    {legStoreTrend.store_basis}
                  </div>
                  {legStoreTrend.partial_months.length > 0 && (
                    <div style={{ fontSize: 11, color: 'var(--c-fg-b45309)', padding: '0 6px 4px' }}>
                      ⚠ {legStoreTrend.partial_months.map(shortPeriod).join(', ')} {legStoreTrend.partial_months.length > 1 ? 'have' : 'has'} not
                      finished collecting. {legStoreTrend.partial_months.length > 1 ? 'They are' : 'It is'} shown but excluded from every Δ —
                      a part-month compared against full ones reads as a collapse at every store at once.
                    </div>
                  )}
                  {!legStoreTrend.all_ties && (
                    <div style={{ fontSize: 11, color: 'var(--c-fg-b45309)', padding: '0 6px 4px' }}>
                      ⚠ Some money reached the company figure that the store axis could not place:
                      {' '}{legStoreTrend.months.filter(m => !legStoreTrend.ties[m]?.ok)
                        .map(m => `${shortPeriod(m)} ${fmt(legStoreTrend.ties[m]?.gap || 0)}`).join(' · ')}.
                      It is reported here rather than spread over the stores.
                    </div>
                  )}
                  {(legStoreTrend.notes || []).map(n => (
                    <div key={n} style={{ fontSize: 11, color: 'var(--c-fg-b45309)', padding: '0 6px 4px' }}>⚠ {n}</div>
                  ))}
                  <div className="table-wrapper">
                    <table style={{ borderCollapse: 'collapse', width: '100%' }}>
                      <thead>
                        <tr style={{ fontSize: 11, color: 'var(--text3)', textAlign: 'right' }}>
                          <th style={{ padding: '3px 8px', textAlign: 'left' }}>Store</th>
                          {legStoreTrend.months.map(m => (
                            <th key={m} style={{ padding: '3px 8px', opacity: legStoreTrend.partial_months.includes(m) ? 0.6 : 1 }}
                              title={legStoreTrend.partial_months.includes(m) ? 'This month has not finished collecting' : m}>
                              {shortPeriod(m)}{legStoreTrend.partial_months.includes(m) ? '*' : ''}
                            </th>
                          ))}
                          <th style={{ padding: '3px 8px' }} title="Last complete month vs first complete month this store appears in">Δ</th>
                          <th style={{ padding: '3px 8px', textAlign: 'left' }} title={legStoreTrend.reads_down_note}>Running down in</th>
                        </tr>
                      </thead>
                      <tbody>
                        {legStoreTrend.stores.map(s => {
                          const key = s.store_key ?? ''
                          const open = legStoreOpen === key
                          return (
                            // A keyed Fragment, not a bare <>: the row and its expanded rung table are
                            // TWO siblings per store, so the key belongs on what wraps them.
                            <Fragment key={key}>
                              <tr style={{ fontSize: 12, borderTop: '1px solid var(--border)', cursor: 'pointer',
                                background: open ? 'var(--bg2)' : undefined,
                                color: s.unattributed ? 'var(--c-fg-b45309)' : undefined }}
                                onClick={() => setLegStoreOpen(open ? null : key)}>
                                <td style={{ padding: '3px 8px' }}>
                                  {open ? '▾ ' : '▸ '}{s.store}
                                  {s.market ? <span style={{ color: 'var(--text3)', fontSize: 11 }}> · {s.market}</span> : null}
                                </td>
                                {legStoreTrend.months.map(m => {
                                  const c = s.months[m]
                                  return (
                                    <td key={m} style={{ padding: '3px 8px', textAlign: 'right',
                                      opacity: c?.partial ? 0.6 : 1,
                                      color: c?.total ? 'inherit' : 'var(--text3)' }}>
                                      {c?.total ? fmt(c.total) : '·'}
                                    </td>
                                  )
                                })}
                                <td style={{ padding: '3px 8px', textAlign: 'right',
                                  color: s.delta == null ? 'var(--text3)' : (s.delta < 0 ? 'var(--c-fg-dc2626)' : 'var(--c-fg-16a34a)') }}
                                  title={s.first && s.last ? `${s.first} → ${s.last}` : 'Seen in one complete month only — no trend'}>
                                  {s.delta == null ? '—' : `${fmt(s.delta)}${s.delta_pct == null ? '' : ` (${s.delta_pct}%)`}`}
                                </td>
                                <td style={{ padding: '3px 8px', fontSize: 11 }}>
                                  {s.worst_rung
                                    ? <span style={{ color: 'var(--c-fg-dc2626)' }}>
                                        <b>{legStoreTrend.ladder_labels[s.worst_rung.key] || s.worst_rung.label}</b>
                                        {' '}{fmt(s.worst_rung.from)} → {fmt(s.worst_rung.to)}
                                        {s.worst_rung.delta_pct == null ? '' : ` (${s.worst_rung.delta_pct}%)`}
                                      </span>
                                    : <span style={{ color: 'var(--text3)' }}>no rung fell</span>}
                                </td>
                              </tr>
                              {open && (
                                <tr style={{ background: 'var(--bg2)' }}>
                                  <td colSpan={legStoreTrend.months.length + 3} style={{ padding: '2px 8px 8px 22px' }}>
                                    <table style={{ borderCollapse: 'collapse', width: '100%' }}>
                                      <thead>
                                        <tr style={{ fontSize: 11, color: 'var(--text3)', textAlign: 'right' }}>
                                          <th style={{ padding: '2px 8px', textAlign: 'left' }}>Month of life</th>
                                          {legStoreTrend.months.map(m => (
                                            <th key={m} style={{ padding: '2px 8px', opacity: legStoreTrend.partial_months.includes(m) ? 0.6 : 1 }}>
                                              {shortPeriod(m)}{legStoreTrend.partial_months.includes(m) ? '*' : ''}
                                            </th>
                                          ))}
                                        </tr>
                                      </thead>
                                      <tbody>
                                        {legStoreTrend.ladder_months.map(rk => (
                                          <tr key={rk} style={{ fontSize: 12 }}>
                                            <td style={{ padding: '2px 8px' }}>{legStoreTrend.ladder_labels[rk] || rk}</td>
                                            {legStoreTrend.months.map(m => {
                                              const v = s.months[m]?.ladder?.[rk] || 0
                                              return (
                                                <td key={m} style={{ padding: '2px 8px', textAlign: 'right',
                                                  opacity: legStoreTrend.partial_months.includes(m) ? 0.6 : 1,
                                                  color: v ? (v < 0 ? 'var(--c-fg-b45309)' : 'inherit') : 'var(--text3)' }}>
                                                  {v ? fmt(v) : '·'}
                                                </td>
                                              )
                                            })}
                                          </tr>
                                        ))}
                                      </tbody>
                                    </table>
                                  </td>
                                </tr>
                              )}
                            </Fragment>
                          )
                        })}
                        <tr style={{ fontSize: 12, borderTop: '2px solid var(--border)', fontWeight: 700 }}>
                          <td style={{ padding: '3px 8px' }}>{legStoreTrend.totals.store}</td>
                          {legStoreTrend.months.map(m => (
                            <td key={m} style={{ padding: '3px 8px', textAlign: 'right',
                              opacity: legStoreTrend.partial_months.includes(m) ? 0.6 : 1 }}>
                              {fmt(legStoreTrend.totals.months[m]?.total || 0)}
                            </td>
                          ))}
                          <td style={{ padding: '3px 8px', textAlign: 'right',
                            color: (legStoreTrend.totals.delta || 0) < 0 ? 'var(--c-fg-dc2626)' : 'var(--c-fg-16a34a)' }}>
                            {legStoreTrend.totals.delta == null ? '—'
                              : `${fmt(legStoreTrend.totals.delta)}${legStoreTrend.totals.delta_pct == null ? '' : ` (${legStoreTrend.totals.delta_pct}%)`}`}
                          </td>
                          <td style={{ padding: '3px 8px', fontSize: 11, color: 'var(--c-fg-dc2626)' }}>
                            {legStoreTrend.totals.worst_rung
                              ? `${legStoreTrend.ladder_labels[legStoreTrend.totals.worst_rung.key] || legStoreTrend.totals.worst_rung.label} ${fmt(legStoreTrend.totals.worst_rung.delta)}`
                              : ''}
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                  <div style={{ fontSize: 11, color: 'var(--text3)', padding: '6px 6px 0', lineHeight: 1.5 }}>
                    {legStoreTrend.reads_down_note} Click a store for its rungs across the same months.
                    {legStoreTrend.stores.some(s => s.unattributed)
                      ? ` “${legStoreTrend.unattributed_label}” is carrier money whose address matched no store — shown as itself, never spread over the stores.`
                      : ''}
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      )}

      {/* Net-profit trend on top */}
      {gpTrendData.length > 1 && (
        <div className="card" style={{ padding: '12px 12px 6px', marginBottom: 20 }}>
          <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 4, paddingLeft: 6 }}>
            📈 Net profit &amp; revenue — last {gpTrendData.length} months{selMarkets.length ? ` · ${selMarkets.join(', ')}` : ' · all stores'}
            {gpTrend?.pending_months?.length ? <span style={{ fontWeight: 400, color: 'var(--c-fg-f59e0b)' }}> · {gpTrend.pending_months.length} month(s) computing (reload)</span> : ''}
          </div>
          <TrendChart data={gpTrendData} height={220}
            series={[{ key: 'net_profit', name: 'Net profit', color: 'var(--c-fg-16a34a)', money: true }, { key: 'total_rev', name: 'Revenue', color: 'var(--c-fg-2e75b6)', money: true, dashed: true }]} />
        </div>
      )}

      {/* Rep view */}
      {!loading && view === 'rep' && (
        <div className="table-wrapper" style={{ marginBottom: 20 }}>
          <table>
            <thead>
              <tr>
                <th>Rep</th><th>Store</th>
                <th style={{ textAlign: 'right' }}>{accLabel}</th>
                <th style={{ textAlign: 'right' }}>Setup GP</th>
                <th style={{ textAlign: 'right' }}>Phone Sales</th>
                <th style={{ textAlign: 'right' }}>Plan GP</th>
                <th style={{ textAlign: 'right' }}>Comm Earned</th>
              </tr>
            </thead>
            <tbody>
              {repRows
                .map((r: any, i: number) => (
                <tr key={i}>
                  <td style={{ fontWeight: 500 }}>{r.storeops_name || r.rep}</td>
                  <td style={{ fontSize: 12, color: 'var(--text3)' }}>{r.store?.substring(0, 30)}</td>
                  <td style={{ textAlign: 'right' }}>{fmt(r.acc_gp)}</td>
                  <td style={{ textAlign: 'right' }}>{fmt(r.setup_gp)}</td>
                  <td style={{ textAlign: 'right' }}>{fmt(r.phone_sales)}</td>
                  <td style={{ textAlign: 'right' }}>{fmt(r.plan_gp)}</td>
                  <td style={{ textAlign: 'right', fontWeight: 700, color: 'var(--accent)' }}>{fmt(r.comm_earned)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Full GP table */}
      {view === 'store' && loading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}><div className="spinner" /></div>
      ) : view === 'store' && (
        <div style={{   background: 'var(--c-bg-ffffff)', border: '1px solid var(--border)', borderRadius: 12 }}>
          {cw.dirty && <div style={{ padding: '4px 10px', fontSize: 11, color: 'var(--text3)' }}><button className="btn" style={{ padding: '2px 8px', fontSize: 11 }} onClick={cw.resetAll}>↺ Reset column widths</button> <span>drag a column edge to resize · double-click to auto-fit</span></div>}
          <table style={{ borderCollapse: 'collapse', tableLayout: 'auto' }}>
            <colgroup>
              <col style={{ width: cw.width('store') }} />
              {COLS.map(c => <col key={c.key} style={{ width: cw.width(c.key) }} />)}
            </colgroup>
            <thead>
              <tr>
                <th style={{ padding: '12px 14px', color: 'var(--c-fg-ffffff)', fontSize: 12, fontWeight: 700, letterSpacing: '0.03em', textAlign: 'left', position: 'sticky', left: 0, top: 0, zIndex: 3, background: 'var(--c-bg-1e3a5f)', whiteSpace: 'nowrap' }}>
                  STORE<ResizeHandle onDown={e => cw.start('store', e)} onReset={() => cw.reset('store')} />
                </th>
                {COLS.map(c => (
                  <th key={c.key} style={{ padding: '12px 10px', color: 'var(--c-fg-ffffff)', fontSize: 12, fontWeight: 700, letterSpacing: '0.03em', textAlign: 'right',
                    position: 'sticky', top: 0, zIndex: 2, background: 'var(--c-bg-1e3a5f)', whiteSpace: 'nowrap',
                    borderLeft: ['comm', 'total_rev', 'rep_pay', 'net_profit'].includes(c.key) ? '2px solid rgba(255,255,255,0.25)' : undefined }}>
                    {c.label}<ResizeHandle onDown={e => cw.start(c.key, e)} onReset={() => cw.reset(c.key)} />
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i} style={{ background: rowStripe(i) }}>
                  <td style={{ padding: '8px 14px', fontWeight: 500, fontSize: 12, position: 'sticky', left: 0, background: rowStripe(i), borderBottom: '1px solid var(--border)' }}>
                    <div>{r.store?.substring(0, 30)}</div>
                    <span style={{ fontSize: 10, padding: '1px 6px', borderRadius: 999, background: 'var(--c-bg-dbeafe)', color: 'var(--c-fg-1e40af)', fontWeight: 600 }}>
                      {r.market || '—'}
                    </span>
                  </td>
                  {COLS.map(c => <Cell key={c.key} val={cellOf(r, c)} col={c} store={r.store} />)}
                </tr>
              ))}
              {rows.length === 0 && (
                <tr><td colSpan={COLS.length + 1} style={{ textAlign: 'center', padding: 40, color: 'var(--text3)' }}>
                  No data — upload files and run calculation
                </td></tr>
              )}
            </tbody>
            {rows.length > 0 && (
              <tfoot>
                <tr style={{ background: 'var(--c-bg-1e3a5f)', fontWeight: 700 }}>
                  <td style={{ padding: '10px 14px', color: 'var(--c-fg-ffffff)', fontSize: 12, position: 'sticky', left: 0, background: 'var(--c-bg-1e3a5f)' }}>
                    TOTAL ({rows.length} stores)
                  </td>
                  {COLS.map(c => {
                    // A QUOTED COLUMN IS NOT SUMMED HERE (§58.9). Unfiltered, the cell shows the
                    // server's own company figure — the books' consolidated net income, which is
                    // NOT the sum of the store rows (money the books place at no store belongs to
                    // consolidated alone). Under a filter it shows a dash and says where the
                    // subset answer lives, rather than adding store rows up and inventing one.
                    if (c.quoted) {
                      const filtered = selStores.length > 0 || selMarkets.length > 0
                      const srv = (data?.totals as Record<string, unknown> | undefined)?.[c.key]
                      const show = !filtered && typeof srv === 'number' ? (srv as number) : null
                      return (
                        <td key={c.key}
                            title={filtered
                              ? 'The books’ net income for a subset of stores is on the P&L report, which re-attributes the statement to the stores you pick. Adding these rows up here would not be it.'
                              : 'The books’ consolidated net income for this month, quoted. It is not the sum of the store rows: money the books place at no store belongs to consolidated alone.'}
                            style={{ padding: '10px 10px', textAlign: 'right', fontSize: 12,
                              color: show === null ? 'var(--c-fg-ffffff)' : show >= 0 ? 'var(--c-fg-86efac)' : 'var(--c-fg-fca5a5)' }}>
                          {show === null ? '—' : fmt(show)}
                        </td>
                      )
                    }
                    const val = (totals as any)[c.key] || 0
                    const color = c.highlight ? (val >= 0 ? 'var(--c-fg-86efac)' : 'var(--c-fg-fca5a5)') : c.red ? 'var(--c-fg-fca5a5)' : 'var(--c-fg-ffffff)'
                    return (
                      <td key={c.key} style={{ padding: '10px 10px', textAlign: 'right', color, fontSize: 12,
                        borderLeft: ['comm', 'total_rev', 'rep_pay', 'net_profit'].includes(c.key) ? '2px solid rgba(255,255,255,0.2)' : undefined }}>
                        {fmt(val)}
                      </td>
                    )
                  })}
                </tr>
              </tfoot>
            )}
          </table>
        </div>
      )}
    </div>
  )
}
