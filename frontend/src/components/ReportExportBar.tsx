'use client'
// ReportExportBar — the RULE FOUR (§3c) export set (Excel · PDF · Print · Send email/WhatsApp) for report
// surfaces that keep their OWN rendering: interactive tables (inline row actions, expanders, clickable
// rows) and dashboard tiles that can't drop into <ReportShell>'s plain table. Give it the ExportColumn[]
// + the CURRENTLY-VISIBLE rows (what you see is what exports) and it renders the identical toolbar
// ReportShell provides, wired to the same lib/export renderers + the universal /notify/send-file path
// (org-scoped; the browser renders the file, the backend delivers it to reps by email/WhatsApp).
//
//   • Pure, read-only tabular report            → prefer <ReportShell columns rows/> (adds filter/group too).
//   • Interactive table / clickable list        → keep your table, add <ReportExportBar columns rows/>.
//   • Dashboard tiles (non-tabular)             → pass `sheets` = a one-sheet [{Metric, Value}] summary
//                                                  (optionally + a detail sheet). See the audit doctrine.
import { ExportButtons, type ExportColumn, type ExportPayload, type ExportSheet } from '@/lib/export'
import { SendReportButton } from '@/lib/send-report'
import { describeStandardFilters, type StandardFilterValue } from '@/lib/standard-filters'

export type { ExportColumn } from '@/lib/export'

export function ReportExportBar({
  title, subtitle, filename, columns, rows, sheets, compact = true, right, style, csv, filters,
}: {
  title: string
  subtitle?: string
  filename?: string
  columns?: ExportColumn[]
  rows?: any[]                                                       // the CURRENTLY-FILTERED/VISIBLE rows
  sheets?: ExportSheet[]                                             // multi-sheet (e.g. tiles + a detail list)
  compact?: boolean
  right?: React.ReactNode
  style?: React.CSSProperties
  csv?: boolean                                                      // opt-in CSV button (same payload)
  // ── WHICH FILTERS PRODUCED THE FILE (index §CORE-84) ───────────────────────────────────────
  // Pass the page's own <StandardFilterBar> value and the exported file NAMES its filters in the
  // watermark, so two runs of one report under different filters are tellable apart. The owner
  // could not tell two December Executive MTD exports apart for exactly this reason.
  //
  // OMITTING IT IS NOT NEUTRAL and is not meant to be: the footer then reads "Filters: not
  // recorded by this report" rather than claiming the file holds everything. That is the honest
  // state for a surface whose filters live somewhere this bar cannot see (a page-local control,
  // a server query string), and it is what `harness_export_states_its_filters.py` counts down.
  filters?: StandardFilterValue
}) {
  const buildPayload = (): ExportPayload => ({
    title, subtitle,
    filename: filename || title.replace(/[^\w]+/g, '_').toLowerCase(),
    sheets: sheets && sheets.length
      ? sheets.map(s => ({ ...s, name: s.name.slice(0, 28), columns: s.columns.filter(Boolean) }))   // keeps heading / pageBreakBefore
      : [{ name: 'Report', columns: (columns || []).filter(Boolean), rows: rows || [] }],
    // `undefined` when the page passed no filter value — see the prop's note: absent and empty are
    // two different facts and this bar must not collapse them.
    scope: filters ? describeStandardFilters(filters) : undefined,
  })
  return (
    <div style={{ display: 'inline-flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', ...style }}>
      {right}
      <ExportButtons payload={buildPayload} compact={compact} csv={csv} />
      {/* Universal Send: renders the file in-browser + delivers via /notify/send-file (email + WhatsApp). */}
      <SendReportButton exportPayload={buildPayload} title={title} compact={compact} />
    </div>
  )
}
export default ReportExportBar
