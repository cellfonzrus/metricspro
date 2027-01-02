'use client'
import ReportShell from '@/components/ReportShell'

// THE BRACKET GRID — ONE RENDERING, READ BY EVERY SCREEN THAT SHOWS IT (index §COMMCALC-145.4).
//
// OWNER ASK 2027-01-01: "the bracket grid be shown on top of the page for thr user to understand".
//
// WHY THIS IS A COMPONENT AND NOT A SECOND TABLE. The grid is asked for on more than one screen, and
// two tables rendering one declaration is the duplicate the house rules forbid: they drift, and the
// day a column is added to the declaration only one of them grows. So the markup lives here once and
// every screen dereferences it. `harness_mr_bracket_plan.py` §G fails the build if a page under
// commcalc builds its own grid table instead.
//
// NOTHING IS COMPUTED HERE. The bands, their floors and the metric names all arrive from the
// server's reading of the tenant's own declaration. The columns are derived FROM THE DATA — one per
// metric the tenant declared — so a tenant with one metric sees one column and a tenant with three
// sees three, with no house list behind either.
//
// RULE TWO: no carrier, tenant, metric or bracket name is written here. All of them are data.

export type BracketGridRow = {
  store_size_key: string
  bracket: string
  min_rate: Record<string, number | null> | null
  rung_pct: Record<string, number | null> | null
}

function pct(v: number | null | undefined) {
  return v === null || v === undefined ? '—' : `${(v * 100).toFixed(1)}%`
}

/** The metrics this tenant declared, in the order its own grid rows state them. */
export function gridMetrics(rows: BracketGridRow[]): string[] {
  const out: string[] = []
  for (const r of rows || []) {
    for (const k of Object.keys(r.min_rate || {})) {
      if (!out.includes(k)) out.push(k)
    }
  }
  return out
}

export default function BracketGrid(
  { rows, sizeKey, highlight }: {
    rows: BracketGridRow[]
    sizeKey?: string
    /** The band a reader is currently working towards, marked so the grid answers "where am I
        aiming" without a second table beside it. */
    highlight?: string | null
  },
) {
  const metrics = gridMetrics(rows)
  return (
    <ReportShell
      title="The bracket grid"
      subtitle={`${rows.length} band${rows.length === 1 ? '' : 's'} declared${sizeKey ? ` · ${sizeKey}` : ''}`}
      filename="replenishment-bracket-grid"
      columns={[
        {
          header: 'Bracket',
          field: 'bracket',
          get: (r: BracketGridRow) => (highlight && r.bracket === highlight
            ? `${r.bracket}  ← aiming here`
            : r.bracket),
        },
        { header: 'Dealer size', field: 'store_size_key', get: (r: BracketGridRow) => r.store_size_key },
        ...metrics.map(m => ({
          header: `${m} — at least`,
          field: `min_${m}`,
          get: (r: BracketGridRow) => pct(r.min_rate ? r.min_rate[m] : null),
        })),
      ]}
      rows={rows}
    />
  )
}
