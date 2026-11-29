// WEEKLY PERFORMANCE REVIEW — what the exported file says (owner 2026-11-16).
//
// PURE. No React, no fetch, no formatting of the screen — just the sheets the one shared toolbar
// (`ReportExportBar` → `lib/export` → `/notify/send-file`) hands to Excel, PDF, Print and Send.
//
// THE RULE THIS FILE EXISTS FOR, borrowed verbatim from Zero Sales (`lib/zero-sales-export.ts`):
// a spreadsheet has no colour, no tooltip and no banner. An item nobody measured must therefore
// export BLANK with its state in words — never 0, which in a cell reads as "we checked and it is
// zero". That distinction is the whole point of a review pack: a district manager acts on it.
import type { ExportSheet } from '@/lib/export'
import { moneyText } from '@/lib/report-totals'

/** A row behind an item, in the shape the server serves for THAT item. Every value a row carries is
 *  a figure, a word or an absence — never a nested object — so one row type serves all seven items
 *  and the page can render any of them without an `any`. */
export type ReviewRow = Record<string, string | number | boolean | null | undefined>
/** A detail block: counts, totals and (for profit) the losing stores. */
export type ReviewDetail = Record<string, string | number | null | undefined | ReviewRow[]>

export type ReviewItem = {
  key: string; label: string; unit: 'money' | 'count' | 'pct'; window: string
  state: 'measured' | 'not_measured'; figure: number | null; reason: string
  rows: ReviewRow[]; detail: ReviewDetail; source: string
  /** WHAT THE FIGURE SAYS, in sentences — the server's (`weekly_review.narrative`). The page, this
   *  file and the downloaded deck print them word for word; none of the three writes its own. */
  narrative?: string[]
}
export type Review = {
  scope: { kind: string; label: string; store_codes: string[]; note: string }
  week: { date_from: string; date_to: string; week_ending: string; label: string }
  items: ReviewItem[]
  coverage: { items: number; measured: number; not_measured: number }
  /** The pack's own opening — what this review is and how complete it is. Server-side, one home. */
  headline?: string[]
}
/** ONE COLUMN OF AN ITEM'S TABLE, as the SERVER declares it.
 *
 *  Owner report 2026-11-29: an aging row rendered five cells under six headings, so every number
 *  after `Devices` sat one column to the left. The cause was three copies of one table's shape —
 *  this screen's headers, this screen's cells, and the deck's `ITEM_COLUMNS` — and the copy that
 *  had lost "Within the window" was the one the deck read. The shape now has one home
 *  (`commcalc/weekly_review_deck.ITEM_COLUMNS`), served on the pack, and this file renders it:
 *  a column cannot exist on one surface and be missing on another.
 *
 *  `kind` is what the figure MEANS, not how it looks — the formatting ruling stays here, with the
 *  money home. `fallback` is the field to read when the first is blank; `null_text` is the word a
 *  NULL must show instead of an em dash, because an empty gap reads as nothing owing. */
export type ItemColumn = {
  heading: string; field: string
  kind: 'text' | 'money' | 'count' | 'days'
  fallback?: string; null_text?: string
}
export type ItemColumns = Record<string, ItemColumn[]>

export type ReviewPack = {
  as_of: string; period: string
  week: Review['week']
  company: Review | null; markets: Review[]; unplaced: Review | null
  /** The table shape for each item, declared by the server. Absent only on a pack served by a
   *  backend older than this field; `itemColumns` then renders nothing rather than guessing. */
  item_columns?: ItemColumns
}

/** The raw figure a column COMPARES when the table is sorted — not the formatted cell, so "$1,000"
 *  does not sort before "$9" and a missing figure stays missing. */
export function columnValue(r: ReviewRow, col: ItemColumn): ReviewRow[string] {
  const v = r[col.field]
  if ((v === null || v === undefined || v === '') && col.fallback) return r[col.fallback]
  return v
}

/** And the same cell as text. `days` carries its unit, because a bare 60 beside a bare 1,704 is two
 *  numbers that look like the same kind of thing. */
export function columnText(r: ReviewRow, col: ItemColumn): string {
  const v = columnValue(r, col)
  if (v === null || v === undefined) {
    if (col.null_text) return col.null_text
    return col.kind === 'money' ? rowMoney(v) : '—'
  }
  if (col.kind === 'money') return rowMoney(v)
  if (col.kind === 'days') return `${v} days`
  return rowText(v)
}

/** THE STATE IN WORDS — one home. The page and the file say the same thing about the same item. */
export const WR_STATE_WORD: Record<string, string> = {
  measured: 'measured',
  not_measured: 'not measured',
}

/** What a figure covers, in words a manager reads. A monthly figure on a weekly pack is honest only
 *  when the pack says it is monthly. */
export const WR_WINDOW_WORD: Record<string, string> = {
  week: 'this week',
  period: 'month to date',
  today: 'as of today',
}

/** Every review in the pack, consolidated first — the order the meeting works through. */
export function reviewsOf(pack: ReviewPack | null): Review[] {
  if (!pack) return []
  const out: Review[] = []
  if (pack.company) out.push(pack.company)
  out.push(...(pack.markets || []))
  if (pack.unplaced) out.push(pack.unplaced)
  return out
}

/** A figure for a CELL: blank when nobody measured it, never 0. */
export function cellFigure(item: ReviewItem): number | '' {
  return item.state === 'measured' && item.figure !== null ? item.figure : ''
}

/** A figure for the SCREEN: an em dash when nobody measured it, never 0. Money goes through the
 *  platform's ONE money home (`report-totals.moneyText`), which already rules that an absent value
 *  is not $0.00 — this report has no business answering that question a second time. */
export function screenFigure(item: ReviewItem): string {
  if (item.state !== 'measured' || item.figure === null) return '—'
  if (item.unit === 'money') return moneyText(item.figure, { absent: '—' })
  if (item.unit === 'pct') return `${item.figure > 0 ? '+' : ''}${item.figure.toFixed(1)}%`
  return item.figure.toLocaleString()
}

type SheetRow = Record<string, string | number>
const cols = (headers: string[]) =>
  headers.map(h => ({ header: h, field: h, get: (r: SheetRow) => r[h] }))

/** The sheets the toolbar exports: the review itself, then the rows behind the measured items. */
export function weeklyReviewSheets(pack: ReviewPack | null): ExportSheet[] {
  const reviews = reviewsOf(pack)
  if (!reviews.length) return []
  const summary = reviews.flatMap(r => r.items.map(i => ({
    Scope: r.scope.label,
    Item: i.label,
    Covers: WR_WINDOW_WORD[i.window] || i.window,
    Figure: cellFigure(i),
    Unit: i.unit,
    State: WR_STATE_WORD[i.state] || i.state,
    'Why not measured': i.state === 'measured' ? '' : i.reason,
    // WHAT IT SAYS, in the server's own sentences — a spreadsheet read on a Monday morning is
    // read by someone who was not in the room when the figure was explained.
    'What it says': (i.narrative || []).join(' '),
    'Read from': i.source,
  })))
  const sheets: ExportSheet[] = [{
    name: 'Review',
    heading: `Weekly Performance Review · week ${pack?.week?.label || ''}`,
    columns: cols(['Scope', 'Item', 'Covers', 'Figure', 'Unit', 'State', 'Why not measured',
                   'What it says', 'Read from']),
    rows: summary,
  }]

  const stores = reviews.flatMap(r => {
    const profit = r.items.find(i => i.key === 'profit')
    if (!profit || profit.state !== 'measured') return []
    return (profit.rows || []).map((s: ReviewRow) => ({
      Scope: r.scope.label, Store: s.store_code, Address: s.address,
      Revenue: s.revenue, 'Net profit': s.net_profit,
    }))
  })
  if (stores.length) {
    sheets.push({ name: 'Profit by store', heading: 'Profit by store',
                  columns: cols(['Scope', 'Store', 'Address', 'Revenue', 'Net profit']),
                  rows: stores, pageBreakBefore: true })
  }

  const carriers = reviews.flatMap(r => {
    const aging = r.items.find(i => i.key === 'aging')
    if (!aging || aging.state !== 'measured' || r.scope.kind !== 'company') return []
    return (aging.rows || []).map((c: ReviewRow) => ({
      Carrier: c.label,
      'Sell within (days)': c.sell_within_days ?? '',
      'Window declared': c.declared ? 'yes' : 'no — the house default answered',
      // DEREFERENCED, never re-summed here: the server's fold counts the devices inside each
      // carrier's own window and serves it on the cell (`within_window`). Adding the buckets up in
      // this file was one of the three copies that let the column go missing elsewhere.
      Devices: c.devices, 'Within the window': c.within_window,
      'Past the window': c.missed, Owed: c.owed,
      'Carrier named by': rowText(c.attribution),
    }))
  })
  if (carriers.length) {
    sheets.push({ name: 'Inventory aging', heading: 'Inventory aging by carrier',
                  columns: cols(['Carrier', 'Sell within (days)', 'Window declared', 'Devices',
                                 'Within the window', 'Past the window', 'Owed',
                                 'Carrier named by']),
                  rows: carriers, pageBreakBefore: true })
  }

  const reps = reviews.flatMap(r => {
    const comm = r.items.find(i => i.key === 'commission')
    if (!comm || comm.state !== 'measured' || r.scope.kind !== 'company') return []
    return (comm.rows || []).map((p: ReviewRow) => ({
      Rep: p.rep, Store: p.store_code, Payout: p.payout,
    }))
  })
  if (reps.length) {
    sheets.push({ name: 'Commission by rep', heading: 'Commission by rep',
                  columns: cols(['Rep', 'Store', 'Payout']), rows: reps, pageBreakBefore: true })
  }
  return sheets
}

/** A count or total off an item's detail block. A detail key nobody served reads 0 HERE and nowhere
 *  else: the caller uses it to decide whether to print a sentence at all, never as a figure. */
export function detailCount(detail: ReviewDetail | undefined, key: string): number {
  const v = detail?.[key]
  return typeof v === 'number' ? v : 0
}

/** A row's cell as text, for a table that renders whatever shape its item carries. */
export function rowText(v: ReviewRow[string]): string {
  return v === null || v === undefined ? '—' : String(v)
}

/** A row's cell as money, blank-safe: an absent figure is an em dash, never $0.00, and a WORD stays
 *  itself. All three rulings are the money home's, dereferenced rather than restated here. */
export function rowMoney(v: ReviewRow[string]): string {
  if (typeof v === 'boolean') return rowText(v)
  return moneyText(v, { absent: '—' })
}
