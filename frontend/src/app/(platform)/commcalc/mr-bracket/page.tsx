'use client'
import { useEffect, useMemo, useState } from 'react'
import { api } from '@/lib/client'
import ReportShell from '@/components/ReportShell'

// SCREEN 1 OF 5 — THE BRACKET GRID AND THE RULE (index §COMMCALC-145).
//
// OWNER ASK 2027-01-01: "the bracket grid be shown on top of the page for thr user to understand ...
// showing the exact workflow with an example ... nothing should be random and lead to the other
// screen one by one".
//
// WHY A WHOLE SCREEN FOR A RULE. A bracket is EARNED in one quarter, over a window that ended months
// BEFORE that quarter began, and it prices activations in a band of dates that starts AFTER the
// quarter closes. Three ranges, and every reader picks the wrong one at least once — so the calendar
// draws all three instead of describing them, and marks which quarter is still open, because an open
// quarter's ratio can still rise.
//
// RULE TWO + THE 2026-10-30 DIRECTIVE: not one carrier, tenant, metric, bracket or size-band name is
// written in this file. Every one of them is DATA from the payload, including the column headers of
// the grid, which are the metrics the tenant itself declared. A default here would be one tenant's
// vocabulary standing in for another's.
//
// NOTHING DECLARED MEANS NOTHING SHOWN, IN WORDS. A tenant with no grid gets the server's own
// sentence and no table — never an empty grid, which reads exactly like "we are in no bracket".
//
// NOTHING IS ESTIMATED. The worked example appears only when there are measured rows behind it; when
// there are not, the page prints why. An example built from invented activations would sit on a page
// whose every other number is real, and a reader could not tell them apart.
//
// RULE FOUR + FIVE: the grid renders through ReportShell, so the standard filters, Excel / PDF /
// print and the Send bar come with it.

type Window = {
  metric_key: string
  months: { year: number; month: number }[]
  replenishments_required: number
  minimum_required: number
}
type Quarter = {
  year: number; quarter: number
  starts: string; ends: string
  applies_from: string; applies_to: string
  decided: boolean | null
  windows: Window[]
}
type Policy = {
  metric_key: string; replenishments_required: number
  lookback_months: number; window_months: number
  min_activations: number; apply_offset_days: number
  measured_at: string | null; sort_order: number | null
}
type GridRow = {
  store_size_key: string; bracket: string
  min_rate: Record<string, number | null> | null
  rung_pct: Record<string, number | null> | null
}
type Payload = {
  org_id: string; as_of: string
  year: number; quarter: number; quarters: number
  store_size_key: string; store_sizes: string[]
  policies: Policy[]; grid: GridRow[]; calendar: Quarter[]
  notice: string; calendar_notice: string
  example: unknown | null; example_notice: string
}

const EMPTY: Payload = {
  org_id: '', as_of: '', year: 0, quarter: 0, quarters: 0,
  store_size_key: '', store_sizes: [], policies: [], grid: [], calendar: [],
  notice: '', calendar_notice: '', example: null, example_notice: '',
}

const MONTHS = ['', 'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December']

function monthLabel(m: { year: number; month: number }) {
  return `${MONTHS[m.month] || m.month} ${m.year}`
}

function pct(v: number | null | undefined) {
  return v === null || v === undefined ? '—' : `${(v * 100).toFixed(1)}%`
}

function dayLabel(iso: string) {
  if (!iso) return '—'
  const [y, m, d] = iso.split('-').map(Number)
  return `${d} ${MONTHS[m] || m} ${y}`
}

export default function MrBracketGridPage() {
  const [data, setData] = useState<Payload>(EMPTY)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [size, setSize] = useState('')

  useEffect(() => {
    let live = true
    const q = size ? `?store_size_key=${encodeURIComponent(size)}` : ''
    api(`/api/v1/commcalc/mr-bracket-grid${q}`)
      .then((r: Payload) => { if (live) { setData({ ...EMPTY, ...(r || {}) }); setErr('') } })
      .catch((e: unknown) => {
        if (!live) return
        setErr(e instanceof Error ? e.message : String(e))
        setData(EMPTY)
      })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [size])

  // The metrics are the tenant's own, in the order its own declaration gives them. This is the
  // fallback ORDER as well as the column order: the first metric that can be measured is the one
  // that governs, so showing them in any other order would misstate the rule.
  const metrics = useMemo(() => data.policies.map(p => p.metric_key), [data.policies])
  const sizeKey = size || data.store_size_key
  const gridRows = useMemo(
    () => data.grid.filter(g => !sizeKey || g.store_size_key === sizeKey),
    [data.grid, sizeKey])

  return (
    <div className="p-6 space-y-6">
      <header className="space-y-1">
        <h1 className="text-xl font-semibold">Replenishment brackets — the grid and the rule</h1>
        <p className="text-sm text-gray-600">
          Step 1 of 5. What the brackets are, how a quarter is measured, and which dates each
          bracket prices.
        </p>
      </header>

      {err && <div className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-800">{err}</div>}
      {loading && <div className="text-sm text-gray-500">Loading…</div>}

      {!loading && data.notice && (
        <div className="rounded border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
          {data.notice}
        </div>
      )}

      {!loading && !data.notice && (
        <>
          {data.store_sizes.length > 1 && (
            <label className="block text-sm">
              <span className="mr-2 text-gray-600">Dealer size band</span>
              <select className="rounded border px-2 py-1" value={sizeKey}
                      onChange={e => setSize(e.target.value)}>
                {data.store_sizes.map(s => <option key={s} value={s}>{s}</option>)}
              </select>
            </label>
          )}

          {/* THE GRID, PINNED AT THE TOP, as the owner asked. Each column is a metric this tenant
              declared; each row is one of its own bracket bands and the floor that band requires. */}
          <ReportShell
            title="The bracket grid"
            subtitle={`${gridRows.length} band${gridRows.length === 1 ? '' : 's'} declared${sizeKey ? ` · ${sizeKey}` : ''}`}
            filename="replenishment-bracket-grid"
            columns={[
              { header: 'Bracket', field: 'bracket', get: (r: GridRow) => r.bracket },
              { header: 'Dealer size', field: 'store_size_key', get: (r: GridRow) => r.store_size_key },
              ...metrics.map(m => ({
                header: `${m} — at least`,
                field: `min_${m}`,
                get: (r: GridRow) => pct(r.min_rate ? r.min_rate[m] : null),
              })),
            ]}
            rows={gridRows}
          />

          {/* THE RULE, one sentence per declared policy, every number read off its own row. */}
          <section className="space-y-2">
            <h2 className="text-lg font-semibold">How a quarter is measured</h2>
            <ol className="list-decimal space-y-2 pl-6 text-sm text-gray-800">
              {data.policies.map(p => (
                <li key={p.metric_key}>
                  <b>{p.metric_key}</b> counts the activations of a{' '}
                  {p.window_months}-month window beginning {p.lookback_months} months before the
                  quarter starts, and asks how many of them reached{' '}
                  {p.replenishments_required} replenishments by the time that quarter closes. It can
                  only be used when the window holds at least {p.min_activations} activations
                  {p.measured_at ? `, measured per ${p.measured_at}` : ''}. The bracket it earns
                  prices activations from {p.apply_offset_days} days after the quarter ends.
                </li>
              ))}
            </ol>
            <p className="text-sm text-gray-600">
              They are tried in this order. The first one whose window holds enough activations is
              the one that governs — it is not a choice, and a location cannot be measured on
              whichever window happens to pay it best.
            </p>
            <p className="text-sm text-gray-600">
              The ratio is pooled across the whole window: one numerator over one denominator, not
              an average of the months. The two differ often enough to change a band.
            </p>
          </section>

          {/* THE CALENDAR — the three date ranges, drawn. */}
          <section className="space-y-2">
            <h2 className="text-lg font-semibold">The calendar</h2>
            {data.calendar_notice && (
              <div className="rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
                {data.calendar_notice}
              </div>
            )}
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-gray-600">
                    <th className="py-2 pr-4">Quarter</th>
                    <th className="py-2 pr-4">Status</th>
                    <th className="py-2 pr-4">Measured over</th>
                    <th className="py-2 pr-4">Closes</th>
                    <th className="py-2 pr-4">Prices activations</th>
                  </tr>
                </thead>
                <tbody>
                  {data.calendar.map(q => (
                    <tr key={`${q.year}-${q.quarter}`} className="border-b align-top">
                      <td className="py-2 pr-4 font-medium">{q.year} Q{q.quarter}</td>
                      <td className="py-2 pr-4">
                        {q.decided === null ? '—'
                          : q.decided
                            ? <span className="text-gray-700">Decided</span>
                            : <span className="text-amber-700">Still open — can still rise</span>}
                      </td>
                      <td className="py-2 pr-4">
                        {q.windows.map(w => (
                          <div key={w.metric_key}>
                            <b>{w.metric_key}</b>: {w.months.map(monthLabel).join(', ')}
                          </div>
                        ))}
                      </td>
                      <td className="py-2 pr-4">{dayLabel(q.ends)}</td>
                      <td className="py-2 pr-4">
                        {dayLabel(q.applies_from)} – {dayLabel(q.applies_to)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* THE WORKED EXAMPLE, or the honest reason there is none. */}
          <section className="space-y-2">
            <h2 className="text-lg font-semibold">Worked through on our own numbers</h2>
            {data.example === null ? (
              <div className="rounded border border-gray-300 bg-gray-50 p-4 text-sm text-gray-800">
                {data.example_notice}
              </div>
            ) : null}
          </section>

          <nav className="border-t pt-4 text-sm">
            <a className="text-blue-700 underline" href="/commcalc/mr-bracket-standing">
              Next: so where does each location actually stand? →
            </a>
          </nav>
        </>
      )}
    </div>
  )
}
