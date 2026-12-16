import { api } from './client'
import { todayISO } from '@/lib/period'
import type { BoxVocabulary, TargetsPayload } from '@/lib/summary-targets'

// ── Reporting / dashboard API ────────────────────────────────────────────────────────────────────
// The native twin of the web reporting pages. Every function hits the SAME endpoint the corresponding
// web dashboard uses (see docs/MOBILE_DASHBOARDS.md), so the phone shows the same reconciled numbers.
// All are GET; auth + org scoping are handled by the shared client. Types are intentionally loose —
// we type only the keys the KPI screens render, and keep an index signature so an added field on the
// server never breaks the app.

const enc = encodeURIComponent

type Dict = Record<string, unknown>

// Build a query string with optional scalars and repeated (multi-value) params, skipping empties.
function qs(scalars: Record<string, string | undefined>, repeats: Record<string, string[] | undefined> = {}): string {
  const out: string[] = []
  for (const [k, v] of Object.entries(scalars)) if (v) out.push(`${enc(k)}=${enc(v)}`)
  for (const [k, arr] of Object.entries(repeats)) for (const v of arr || []) if (v) out.push(`${enc(k)}=${enc(v)}`)
  return out.length ? `?${out.join('&')}` : ''
}

// The shared filter-option lists (stores / markets / reps) for the signed-in org — one source for
// every dashboard's filter bar. Best-effort on the server (never 500s).
export type FilterOptions = {
  stores: { store: string; market: string | null }[]
  markets: string[]
  reps: { id: string; label: string; sublabel?: string | null }[]
}
export function getFilterOptions() {
  return api.get<FilterOptions>('/api/v1/core/filter-options')
}

// Filters the reports accept. Not every endpoint honours every field (see each getter) — the UI only
// shows a control where it actually does something.
export type ReportFilters = {
  stores?: string[]
  markets?: string[]
  reps?: string[]
  dateFrom?: string
  dateTo?: string
}

// account/overview — P&L headline per scope (consolidated / company / store).
export type OverviewScope = {
  scope_key: string
  scope_label: string
  revenue?: number
  gross_profit?: number
  net_income?: number
  assets?: number
  balanced?: boolean
  model?: string | null
  computed_at?: string | null
}
export type Overview = {
  period: string
  computed: boolean
  companies: { id: string; name: string }[]
  scopes: OverviewScope[]
}
export function getOverview(period: string) {
  return api.get<Overview>(`/api/v1/account/overview/${enc(period)}`)
}

export type Narrative = { headline?: string; facts?: Dict; [k: string]: unknown }
export function getOverviewNarrative(period: string) {
  return api.get<Narrative>(`/api/v1/account/overview/${enc(period)}/narrative`)
}

// commcalc/exec-mtd — the sales/activation MTD engine. by_location & by_employee each carry a
// {rows, total}; `total` holds total_activation, amount, acc_sales, and the mix breakdown.
export type ExecTotal = {
  total_activation?: number
  activation?: number
  port?: number
  byod?: number
  tablet?: number
  home_internet?: number
  upgrade?: number
  total_phones?: number
  // `boxes` is the device gate's own verdict per sales line, rolled up from the one shared cell
  // aggregation (index §COMMCALC-126). It is only a figure where `box_vocabulary.basis` says the
  // company declared its own words — see `boxValue` in @/lib/summary-targets.
  boxes?: number
  amount?: number
  acc_sales?: number
  [k: string]: unknown
}
export type ExecRow = { label?: string; name?: string; store?: string; employee?: string } & ExecTotal
export type ExecMtd = {
  period: string
  by_location?: { rows: ExecRow[]; total: ExecTotal }
  by_employee?: { rows: ExecRow[]; total: ExecTotal }
  activation_source?: string
  /** What the box count was gated on — declared or not, and on which field and operator. */
  box_vocabulary?: BoxVocabulary
  [k: string]: unknown
}
// Full SERVER-SIDE filtering: stores/markets/reps + an inclusive date window (clamped to the month).
export function getExecMtd(period: string, f: ReportFilters = {}) {
  const q = qs(
    { today: todayISO(), date_from: f.dateFrom, date_to: f.dateTo },
    { stores: f.stores, markets: f.markets, reps: f.reps },
  )
  return api.get<ExecMtd>(`/api/v1/commcalc/exec-mtd/${enc(period)}${q}`)
}
// commcalc/exec-mtd/{period}/targets — the SAME report's goals, served separately so the counts can
// paint while the targets fold runs (index §COMMCALC-126). It honours stores / markets / reps and
// takes NO date range on purpose: a target is a MONTH's figure, and the payload's `basis` says so.
export function getExecMtdTargets(period: string, f: ReportFilters = {}) {
  const q = qs({ today: todayISO() }, { stores: f.stores, markets: f.markets, reps: f.reps })
  return api.get<TargetsPayload>(`/api/v1/commcalc/exec-mtd/${enc(period)}/targets${q}`)
}
export function getExecMtdNarrative(period: string) {
  return api.get<Narrative>(`/api/v1/commcalc/exec-mtd/${enc(period)}/narrative?today=${enc(todayISO())}`)
}

// commcalc/sales-report — txns / activations / revenue / gp, plus per store/rep/day rows.
export type SalesTotals = {
  txns?: number
  lines?: number
  activations?: number
  byod?: number
  upgrades?: number
  swaps?: number
  accessory_rev?: number
  revenue?: number
  gp?: number
  [k: string]: unknown
}
export type SalesReport = {
  period: string
  source?: string
  totals: SalesTotals
  rows: Dict[]
  [k: string]: unknown
}
export function getSalesReport(period: string) {
  return api.get<SalesReport>(`/api/v1/commcalc/sales-report?period=${enc(period)}`)
}
export function getSalesNarrative(period: string) {
  return api.get<Narrative>(`/api/v1/commcalc/sales-report/narrative?period=${enc(period)}`)
}

// commcalc/gp — store & company P&L; per-store net_profit + attainment.
export type GpTotals = {
  total_rev?: number
  comm?: number
  reimb?: number
  phone_sales?: number
  acc_gp?: number
  rep_pay?: number
  exp_total?: number
  net_profit?: number
  net_excl_mdf?: number
  [k: string]: unknown
}
export type GpStoreRow = {
  store?: string
  store_code?: string
  store_name?: string
  net_profit?: number
  total_rev?: number
  net_profit_target?: number
  net_profit_attainment?: number
  [k: string]: unknown
}
export type GpReport = {
  period: string
  totals: GpTotals
  store_rows: GpStoreRow[]
  rep_rows: Dict[]
  [k: string]: unknown
}
// gp accepts a SINGLE `market` (server-side, exact match); store scoping is by the caller's RBAC span.
export function getGpReport(period: string, market = '') {
  const q = qs({ view: 'store', market: market || undefined })
  return api.get<GpReport>(`/api/v1/commcalc/gp/${enc(period)}${q}`)
}

// commcalc/commissions — a bare LIST of per-rep rows (no totals object); we sum total_payout.
export type CommissionRow = {
  rep?: string
  name?: string
  employee_id?: string
  store?: string
  market?: string | null
  total_payout?: number
  tier?: string | number
  kpis_met?: number
  total_kpis?: number
  [k: string]: unknown
}
export function getCommissions(period: string) {
  return api.get<CommissionRow[]>(`/api/v1/commcalc/commissions/${enc(period)}`)
}

// pos/reports/kpis — live store rollups (today / week / month) + inventory counts. Server scopes to
// the caller's stores, so this is safe for any store-level user. No period param — it's "now".
export type PosKpis = {
  today: { count: number; total: number }
  week: { count: number; total: number }
  month: { count: number; total: number }
  customers: number
  products: number
  in_stock_units: number
}
export function getPosKpis() {
  return api.get<PosKpis>('/api/v1/pos/reports/kpis')
}

// storeops/employees — the roster the caller may view, scoped to their reporting span. Powers the
// employee-dashboard picker so an admin/DM can look at any rep in their span (a rep sees only self).
export type EmployeeLite = {
  employee_id?: string
  full_name?: string
  name?: string
  first_name?: string
  last_name?: string
  home_store?: string
  store?: string
  role?: string
  [k: string]: unknown
}
export function getEmployees() {
  return api.get<{ employees?: EmployeeLite[] } | EmployeeLite[]>('/api/v1/storeops/employees')
}

// core/employee-dashboard — one rep's full performance bundle. Access is enforced server-side (#13):
// own record always; a manager only within their span; anyone else asking for another → 403. Pay is
// stripped when viewing someone else without pay-visibility. employee_id is a query param.
export type EmployeeDashboard = {
  employee?: { employee_id?: string; name?: string; rep_name?: string; store?: string; role?: string; pay_rate?: number }
  period?: string
  commission?: Dict | null
  commission_tracking?: { period?: string; total_payout?: number; tier?: string | number }[] | null
  // See earnings.ts' EmployeeDashboard.hours for what these mean: `actual_hours` is the MEASURED
  // figure and is null when nothing was clocked (owner 2026-11-27, index §14y).
  hours?: { scheduled_hours?: number; actual_hours?: number | null; pay_rate?: number; scheduled_pay?: number; actual_pay?: number; shifts?: number; unmeasured_hours?: number | null; paid_hours?: number | null; state?: string; sentence?: string | null; hours_basis?: string | null; hours_basis_reason?: string | null; hours_basis_mixed?: boolean; window_label?: string } | null
  schedule?: { date?: string; store_code?: string; start_time?: string; end_time?: string; [k: string]: unknown }[] | null
  targets?: { acc_target?: number; acc_comm?: number } | null
  report_card?: { tier?: string | number; kpis_met?: number; total_kpis?: number; commission_earned?: number; flags_count?: number; chargebacks_count?: number; chargebacks_total?: number } | null
  flags?: Dict[] | null
  chargebacks?: Dict[] | null
  phone_priority?: { imei?: string; device_model?: string; due_date?: string; net_owed?: number; owed?: number }[] | null
  widgets?: Dict
  [k: string]: unknown
}
export function getEmployeeDashboard(employeeId: string, period: string) {
  return api.get<EmployeeDashboard>(
    `/api/v1/core/employee-dashboard?employee_id=${enc(employeeId)}&period=${enc(period)}`,
  )
}
