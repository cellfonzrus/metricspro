// MONTH REVIEW — the screen's and the file's own derivations (owner ask 2026-12-07, §COMMCALC-103).
//
// Owner, verbatim: *"i need this month over momnth pdf in the management dashboard as an on demand
// pdf in the same format"* and *"also need the p&l for each store for teh last 4 months"*.
//
// PURE. No React, no fetch. Every FIGURE here is the server's (`commcalc/month_review.py`, which in
// turn quotes `sales_comparison.tally` and `account.statement_engine.profit_by_store`); this file
// chooses nothing but how a figure is spelled and how an ABSENCE is spelled.
//
// THE RULE THIS FILE EXISTS FOR, borrowed verbatim from the Weekly Performance Review: a
// spreadsheet has no colour, no tooltip and no banner, and a screen cell has no room for a
// sentence. A half nobody could read must therefore render and export BLANK with its reason beside
// it — never 0. In a profit column a 0 reads as "we measured it, and the store broke even", which
// is the fake-zero class this platform treats as a defect rather than a rounding choice.
//
// THE SCREEN NEVER SUMS. There is no derived totals row here on purpose: a table narrowed by the
// filter bar that adds up its own visible rows publishes a company figure it never read. The
// pack's `totals` are the server's, measured over the same scope it was asked for.
import type { ExportColumn, ExportSheet } from '@/lib/export'
import type { DrillPanel } from '@/components/DrillDownPanel'

/** A metric's unit, as the PACK declares it — never guessed from the key's spelling. */
export type MetricKind = 'money' | 'count' | 'pct'
export type Metric = { key: string; label: string; kind: MetricKind; source: 'sales' | 'pl' }

/** A month's cell for one store. Every metric key the pack declared is a figure or an absence. */
export type MonthCell = {
  [metric: string]: number | null | undefined | string | string[] | Record<string, number | null>
} & {
  /** Why the whole cell is empty: `not_trading` where the store was not open that month. */
  absent?: string | null
  /** The metrics withheld for this month because the fields they read were mostly blank. */
  suppressed?: string[] | null
  /** The statement's own words for a profit half nobody could read. */
  pl_reason?: string | null
  pl?: Record<string, number | null> | null
}
export type Change = {
  current: number | null; previous: number | null; delta: number | null; pct: number | null
}
export type StoreRow = {
  store_key: string; label: string; store_code: string | null; market: string | null
  months: Record<string, MonthCell>
  change: Record<string, Change>
}
export type ClassificationCoverage = {
  comparable: boolean; ratio: number | null; measured: number | null; lines: number | null
  why: string
}
export type MonthReviewPack = {
  company: string
  months: string[]
  latest: string | null
  previous: string | null
  scope_label?: string
  metrics: Metric[]
  stores: StoreRow[]
  markets: string[]
  totals: { months: Record<string, Record<string, number | null>>
            change: Record<string, Change> }
  coverage: {
    classification: Record<string, ClassificationCoverage>
    classification_note: string
    device_vocabulary: { declared: boolean; departments: string[]; basis: string }
    profit: Record<string, { readable?: boolean; measured?: boolean; reason: string }>
    /** Store rows the BOOKS name and the sale feed never does — usually a duplicate mapping row.
     *  Reported, never merged: two rows the tenant declared are two stores here. */
    books_only_stores?: string[]
    books_only_note?: string
  }
  params?: Record<string, string | number | boolean>
  /** THE ROWS BEHIND EVERY FIGURE (§CORE-17), keyed `month.<period>.<metric>`. The server builds
   *  these through `core/report_drilldown`; this file only decides which key a cell asks for. */
  drilldown?: Record<string, DrillPanel>
  /** Why a metric gets NO panel, in the server's own words. The four P&L figures are refused one:
   *  they are a derived statement, not a sum of this report's rows. */
  drilldown_refused?: Record<string, string>
  /** THE REQUEST BUDGET (owner report 2026-12-07). `statement_engine.profit_by_store` costs what a
   *  tenant's books cost — 15.8s a month on one tenant, 55.1s on another — and gunicorn abandons a
   *  request after 120s, so the four-month pack for the bigger tenant was killed every time and
   *  this screen showed "no store in this scope traded". The server now spends what it may and
   *  NAMES the months it did not reach, so the screen asks for those one at a time. */
  pl_computed?: string[]
  pl_pending?: string[]
  pl_budget_s?: number
  read_seconds?: number
  error?: string
}

/** FOLD ONE MONTH'S PROFIT AND LOSS, fetched on its own, into the pack already on screen.
 *
 *  Only that month's P&L fields move, and only for a store the PATCH actually carries: the sales
 *  half, the change columns, the totals and every other month are the first read's and stay
 *  untouched, so a follow-up request can never restate a figure it was not asked about. A store the
 *  patch does not name keeps its pending reason rather than being emptied — a merge that blanks
 *  what it could not find would turn a slow month into a month of nothing, which is the fake-zero
 *  class this report refuses everywhere else.
 *
 *  Returns the SAME pack object when there is nothing to merge, so a caller may use identity to
 *  decide whether to re-render. */
export function mergePlMonth(
  pack: MonthReviewPack | null, patch: MonthReviewPack | null, month: string,
): MonthReviewPack | null {
  const m = String(month || '').trim()
  if (!pack || !patch || !m) return pack
  if (!(pack.months || []).includes(m)) return pack
  // The patch must have actually computed it. A patch whose own budget ran out carries the same
  // pending reason, and merging that would be writing an absence over an absence.
  if (!(patch.pl_computed || []).includes(m)) return pack

  const PL = ['pl', 'pl_revenue', 'pl_gross_profit', 'pl_opex', 'pl_net_income', 'pl_reason']
  const from = new Map((patch.stores || []).map(r => [r.store_key, r.months?.[m]]))
  const stores = (pack.stores || []).map(row => {
    const cell = from.get(row.store_key)
    if (!cell) return row
    const merged: MonthCell = { ...row.months[m] }
    for (const k of PL) merged[k] = cell[k] as MonthCell[string]
    return { ...row, months: { ...row.months, [m]: merged } }
  })

  const totals = { ...pack.totals,
                   months: { ...pack.totals?.months,
                             [m]: { ...(pack.totals?.months?.[m] || {}) } } }
  const pmonth = patch.totals?.months?.[m] || {}
  for (const k of PL) {
    if (k === 'pl' || k === 'pl_reason') continue
    totals.months[m][k] = (pmonth[k] ?? null) as number | null
  }

  return {
    ...pack,
    stores,
    totals,
    coverage: { ...pack.coverage,
                profit: { ...pack.coverage?.profit,
                          [m]: patch.coverage?.profit?.[m] ?? pack.coverage?.profit?.[m] } },
    pl_computed: [...new Set([...(pack.pl_computed || []), m])].sort(),
    pl_pending: (pack.pl_pending || []).filter(x => x !== m),
  }
}

/** THE KEY A CELL ASKS FOR — the one spelling, so the screen and the server cannot drift. Server
 *  twin: `commcalc/month_review_drilldown.month_key`. */
export function drillKey(period: string, metric: string): string {
  return `month.${(period || '').trim()}.${(metric || '').trim()}`
}

/** The panel for one month's total of one metric, or null when this figure has none. A metric the
 *  server REFUSED returns null here too: the reason belongs beside the table, not in a cell. */
export function drillFor(pack: MonthReviewPack | null, period: string,
                         metric: string): DrillPanel | null {
  return (pack?.drilldown || {})[drillKey(period, metric)] || null
}

/** Why this metric is served no panel, or '' when it is served one. */
export function drillRefusal(pack: MonthReviewPack | null, metric: string): string {
  return (pack?.drilldown_refused || {})[metric] || ''
}

/** The one spelling of an absence, on the screen and in a chart legend. */
export const ABSENT = '—'

const MONTH_WORD = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
                    'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** `2026-11` → `Nov 2026`. A month this cannot read comes back UNCHANGED rather than respelled:
 *  §CORE-66's lesson is that a gate which quietly respells a period breaks every caller that
 *  compares it. */
export function monthHeading(ym: string): string {
  const m = /^(\d{4})-(\d{2})$/.exec(String(ym || ''))
  if (!m) return String(ym || '')
  const i = Number(m[2]) - 1
  return i >= 0 && i < 12 ? `${MONTH_WORD[i]} ${m[1]}` : String(ym)
}

function numOrNull(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null
  const n = typeof v === 'number' ? v : Number(v)
  return Number.isFinite(n) ? n : null
}

/** A figure in its declared unit, or the absence mark. A real 0 is a figure and stays one. */
export function cellText(v: unknown, kind: MetricKind): string {
  const n = numOrNull(v)
  if (n === null) return ABSENT
  if (kind === 'pct') return `${n.toFixed(1)}%`
  if (kind === 'count') return n.toLocaleString('en-US')
  const body = `$${Math.abs(n).toLocaleString('en-US', { maximumFractionDigits: 0 })}`
  return n < 0 ? `-${body}` : body
}

/** Latest against the month before it. A side nobody measured makes the whole change absent — a
 *  fall from a figure nobody measured is not a fall. */
export function changeText(c: Change | undefined, kind: MetricKind): string {
  if (!c || c.delta === null || c.delta === undefined) return ABSENT
  const sign = c.delta > 0 ? '+' : c.delta < 0 ? '-' : ''
  const body = cellText(Math.abs(c.delta), kind)
  const pct = c.pct === null || c.pct === undefined ? '' : ` (${c.pct > 0 ? '+' : ''}${c.pct.toFixed(1)}%)`
  return `${sign}${body}${pct}`
}

export type ScreenCell = {
  text: string
  value: number | null
  /** The sentence behind an absence: why this store, this month, this metric is blank. */
  note: string
  absent: string | null
}
export type ScreenRow = {
  store_key: string; label: string; store_code: string | null; market: string | null
  cells: ScreenCell[]
  change: string
  /** The change as its NUMBER, so a header sorts +9% below +80% rather than above it. null when
   *  the pack could not measure a change — an absence, never a zero. */
  changePct: number | null
  /** Never set — see the header note. Kept so a caller cannot silently invent one. */
  isTotal?: false
}

function metricOf(pack: MonthReviewPack, key: string): Metric {
  return pack.metrics.find(m => m.key === key)
      || { key, label: key, kind: 'count', source: 'sales' }
}

/** WHY this cell is blank, in the server's words, with the pack's own fallbacks. */
function noteFor(pack: MonthReviewPack, cell: MonthCell, month: string, metric: Metric): string {
  if (cell.absent) return 'the store was not trading in this month'
  if (metric.source === 'pl') {
    return String(cell.pl_reason || pack.coverage?.profit?.[month]?.reason || '')
  }
  if ((cell.suppressed || []).includes(metric.key)) {
    return String(pack.coverage?.classification?.[month]?.why || '')
  }
  return ''
}

/** One row per store, one cell per month, in the pack's order — which is the server's sort by
 *  market then store, so the screen and the PDF list the estate the same way. */
export function storeRows(pack: MonthReviewPack | null, metricKey: string): ScreenRow[] {
  if (!pack) return []
  const metric = metricOf(pack, metricKey)
  return (pack.stores || []).map(s => ({
    store_key: s.store_key,
    label: s.label,
    store_code: s.store_code,
    market: s.market,
    cells: (pack.months || []).map(m => {
      const cell = (s.months || {})[m] || {}
      const value = numOrNull(cell[metricKey])
      return {
        text: cellText(value, metric.kind),
        value,
        note: value === null ? noteFor(pack, cell, m, metric) : '',
        absent: (cell.absent as string) || null,
      }
    }),
    change: changeText((s.change || {})[metricKey], metric.kind),
    changePct: numOrNull(((s.change || {})[metricKey] || {}).pct),
  }))
}

/** WHAT A HEADER SORTS ON — the ONE accessor the screen hands `useTableSort` (owner directive
 *  2026-08-10, "sort function by clicking on the header for all reports").
 *
 *  A month sorts on its NUMBER and never on the text in the cell: "$1,200" and "$900" compare the
 *  wrong way round as strings, and `—` would sort among the figures. A cell nobody measured returns
 *  null, which `sortRows` orders as an absence rather than as a zero — the same rule the rest of
 *  this file keeps. A column this report does not serve returns null rather than guessing, so a
 *  renamed field fails visibly instead of sorting on something arbitrary. */
export function monthReviewCell(row: ScreenRow, field: string, months: string[]): unknown {
  if (field === 'store') return row.label
  if (field === 'market') return row.market
  if (field === 'change') return row.changePct
  const i = (months || []).indexOf(field)
  return i < 0 ? null : (row.cells[i]?.value ?? null)
}

/** The server's measured total for a month — never a sum of the rows on screen. */
export function totalCell(pack: MonthReviewPack | null, month: string, metricKey: string): ScreenCell {
  if (!pack) return { text: ABSENT, value: null, note: '', absent: null }
  const metric = metricOf(pack, metricKey)
  const value = numOrNull((pack.totals?.months?.[month] || {})[metricKey])
  return {
    text: cellText(value, metric.kind), value, absent: null,
    note: value === null
      ? (metric.source === 'pl'
          ? String(pack.coverage?.profit?.[month]?.reason || '')
          : String(pack.coverage?.classification?.[month]?.why || ''))
      : '',
  }
}

function cols(headers: string[]): ExportColumn[] {
  return headers.map(h => ({ header: h, get: (r: Record<string, unknown>) => r[h] as string }))
}

/** A figure as a SPREADSHEET cell: a number where one was measured, an EMPTY cell where it was
 *  not. A file outlives the screen and carries no note, so an absence must survive the download
 *  rather than becoming a 0 somebody later sums. */
function rawCell(v: unknown): number | '' {
  const n = numOrNull(v)
  return n === null ? '' : n
}

function metricSheet(pack: MonthReviewPack, source: 'sales' | 'pl', name: string): ExportSheet {
  const months = pack.months || []
  const metrics = (pack.metrics || []).filter(m => m.source === source)
  const rows: Record<string, string | number>[] = []
  for (const s of pack.stores || []) {
    for (const metric of metrics) {
      const row: Record<string, string | number> = {
        Market: s.market || '', Store: s.label, Code: s.store_code || '', Metric: metric.label,
      }
      const notes: string[] = []
      for (const m of months) {
        const cell = (s.months || {})[m] || {}
        row[monthHeading(m)] = rawCell(cell[metric.key])
        const why = numOrNull(cell[metric.key]) === null ? noteFor(pack, cell, m, metric) : ''
        if (why) notes.push(`${monthHeading(m)}: ${why}`)
      }
      const ch = (s.change || {})[metric.key]
      row.Change = ch && ch.delta !== null && ch.delta !== undefined ? ch.delta : ''
      row['Change %'] = ch && ch.pct !== null && ch.pct !== undefined ? ch.pct : ''
      // THE REASON TRAVELS WITH THE BLANK, because a spreadsheet has no tooltip.
      row['Why a month is blank'] = notes.join(' · ')
      rows.push(row)
    }
  }
  const scope = pack.scope_label || 'All stores'
  return {
    name,
    heading: `Month Review — ${name} · ${pack.company || ''} · ${scope}`,
    subheading: `${months.map(monthHeading).join(' · ')}. A month nobody could measure is blank, `
      + 'never 0, and the reason is in the last column.',
    columns: cols(['Market', 'Store', 'Code', 'Metric', ...months.map(monthHeading),
                   'Change', 'Change %', 'Why a month is blank']),
    rows,
  }
}

function coverageSheet(pack: MonthReviewPack): ExportSheet {
  const rows = (pack.months || []).map(m => {
    const cl = pack.coverage?.classification?.[m]
    const pl = pack.coverage?.profit?.[m]
    return {
      Month: monthHeading(m),
      'Counts comparable': cl ? (cl.comparable ? 'Yes' : 'No') : '',
      'Lines classified': cl ? rawCell(cl.measured) : '',
      'Lines read': cl ? rawCell(cl.lines) : '',
      Why: cl ? cl.why || '' : '',
      Statement: pl ? (pl.readable ? 'Read' : pl.reason || 'Not read') : '',
    }
  })
  return {
    name: 'Coverage',
    heading: `Month Review — what was measurable · ${pack.company || ''}`,
    subheading: pack.coverage?.classification_note
      || 'Each month states whether its classified counts are comparable with the others.',
    columns: cols(['Month', 'Counts comparable', 'Lines classified', 'Lines read', 'Why',
                   'Statement']),
    rows,
    pageBreakBefore: true,
  }
}

/** The sheets the one shared toolbar (`ReportExportBar` → `lib/export` → `/notify/send-file`)
 *  hands to Excel, PDF, Print and Send. The sales half and the profit half are separate sheets
 *  because they come from two producers and a reader must be able to tell which is which. */
export function monthReviewSheets(pack: MonthReviewPack | null): ExportSheet[] {
  if (!pack || !(pack.stores || []).length) return []
  return [
    metricSheet(pack, 'sales', 'Sales'),
    { ...metricSheet(pack, 'pl', 'Profit and loss'), pageBreakBefore: true },
    coverageSheet(pack),
  ]
}

// ── THE DOCUMENT THAT IS BUILT OFF THE REQUEST (§COMMCALC-103.8) ───────────────────────────────
//
// Owner's choice, 2026-12-07, from three offered: **"Build it in the background"** — *"You press
// Download, it is prepared and then delivered. Nothing is held up, but it is a bigger build and
// arrives a few minutes later."*
//
// WHY the button cannot just fetch the file. `profit_by_store` costs ~2s a store, so the complete
// four-month pack is 267s on a 30-store tenant, and `backend/Dockerfile` runs gunicorn with
// `--timeout 120`: the request is KILLED, and a killed worker cannot say why. So the press ASKS the
// server to build it, the screen waits, and the bytes are fetched once the server says ready.
//
// WHAT IS PURE HERE and what is not: this file decides what the screen should do next and what the
// person is told; the component owns the fetching and the timer. The STATE is the server's own
// (`month_review_build.view`) — there is no second copy of "where is my document up to" to drift.

/** Where a background build is up to, as `GET /month-review/pdf/status` answers it. */
export type PdfJobView = {
  job?: string
  state?: 'none' | 'queued' | 'building' | 'ready' | 'failed' | 'unavailable'
  ready?: boolean
  /** False while migration 1152 waits: the queue is not there, so there is nothing to wait for. */
  available?: boolean
  sentence?: string
  waited_s?: number | null
  fresh?: boolean
  build_seconds?: number | null
  months?: string[]
}

/** What the screen should do next.
 *
 *  `live` is the honest fall-through, NOT a failure: with no queue on this database the download
 *  still serves the months one request can afford (§COMMCALC-103.7), which is what the button did
 *  before this existed. A screen that waited for a build nobody is making would be worse than the
 *  partial document it already had.
 */
export type PdfStep = 'download' | 'wait' | 'retry' | 'live'

/** HOW LONG THE SCREEN WAITS before it stops promising a document. Matches the server's
 *  `STALE_CLAIM_S`: past that the server itself treats the build as dead and lets another process
 *  take it, so a screen still waiting is waiting on nothing. */
export const PDF_WAIT_CEILING_S = 900

export function pdfStep(view: PdfJobView | null | undefined): PdfStep {
  if (!view) return 'live'
  if (view.available === false || view.state === 'unavailable') return 'live'
  if (view.ready === true) return 'download'
  if (view.state === 'queued' || view.state === 'building') {
    return (view.waited_s || 0) > PDF_WAIT_CEILING_S ? 'retry' : 'wait'
  }
  // `none` (nobody has asked) and `failed` are both "press it again": one has nothing to wait for,
  // the other has a build that will not finish. Neither is ever reported as ready.
  return 'retry'
}

/** The words on the button while a document is being prepared. The server's own sentence is what a
 *  NOTICE shows; a button has room for three words, so it gets its own short ones. */
export function pdfButtonLabel(view: PdfJobView | null | undefined, busy: boolean): string {
  if (!busy) return '⬇ Download PDF'
  const step = pdfStep(view)
  if (step === 'wait') {
    const mins = Math.floor((view?.waited_s || 0) / 60)
    return mins >= 1 ? `Preparing… ${mins}m` : 'Preparing…'
  }
  return 'Building…'
}
