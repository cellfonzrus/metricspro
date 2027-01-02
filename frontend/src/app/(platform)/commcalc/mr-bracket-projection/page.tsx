'use client'
import { useEffect, useState } from 'react'
import { api } from '@/lib/client'
import ReportShell from '@/components/ReportShell'

// SCREEN 3 OF 5 — WHAT A MONTH WILL PAY, PRICED BY THE BRACKET EACH ACTIVATION EARNED
// (index §COMMCALC-145.3).
//
// OWNER ASK 2027-01-01: "a report linking the 7mr and 4 Mr for each of the previous quarters as
// defined in the manual to asses the projected commision for a given month".
//
// THE ONE IDEA THIS SCREEN EXISTS TO MAKE VISIBLE. The bracket attaches to the ACTIVATION, not to
// the payment. A payment arriving in February can be the second rung of a January activation and
// the fourth of a November one — and those two activations were priced by DIFFERENT quarters'
// brackets. So a month's figure is a sum over cohorts at different rates, and this page shows the
// cohorts rather than the blended figure, because a reader cannot take a blended figure apart.
//
// NOTHING HERE IS COMPUTED IN THE BROWSER. Every amount and every date arrives resolved from the
// same projection the company-wide forecast uses, over a ladder resolved from the tenant's own
// declared rates. This page arranges them.
//
// FOUR ABSENCES, FOUR SENTENCES, ALL OF THEM FROM THE SERVER. A rule nobody wrote, a file nobody
// loaded, a rate nobody declared and a bracket nobody priced are different things to go and do, and
// none of them is ever rendered as "this month pays nothing" — which is a figure, and a false one.
//
// RULE TWO: no carrier, tenant, metric or bracket name is written here. All of them are data.

type Row = {
  date: string; rung: number; amount: number; count: number
  activation_date: string
  location: string; location_label: string
  bracket: string | null; metric_key: string | null; activation_quarter: string
}
type QuarterCell = {
  activation_quarter: string; amount: number; count: number; brackets: string[]
}
type Placement = {
  bracket: string | null; metric_key: string | null; rate: number | null
  why: string; tried: string[]
}
type Payload = {
  org_id: string; as_of: string; period: string; start: string; end: string
  store_size_key: string; store_sizes: string[]
  rows: Row[]; by_quarter: QuarterCell[]
  brackets: Record<string, Record<string, Placement>>
  total: number | null
  contractual_total: number | null
  withdrawable_total: number | null
  unstated_total: number | null
  declared: boolean
  quarters: string[]
  unmeasured_locations: string[]
  unpriced_brackets: string[][]
  location_labels: Record<string, string>
  notice: string
  note: string | null
  spread_note: string | null
}

const EMPTY: Payload = {
  org_id: '', as_of: '', period: '', start: '', end: '', store_size_key: '', store_sizes: [],
  rows: [], by_quarter: [], brackets: {}, total: null, contractual_total: null,
  withdrawable_total: null, unstated_total: null, declared: false, quarters: [],
  unmeasured_locations: [], unpriced_brackets: [], location_labels: {}, notice: '',
  note: null, spread_note: null,
}

function money(v: number | null) {
  if (v === null || v === undefined) return '—'
  return v.toLocaleString(undefined, { style: 'currency', currency: 'USD' })
}

function pct(v: number | null) {
  return v === null || v === undefined ? '—' : `${(v * 100).toFixed(1)}%`
}

export default function MrBracketProjectionPage() {
  const [data, setData] = useState<Payload>(EMPTY)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [period, setPeriod] = useState('')

  useEffect(() => {
    let live = true
    const q = period ? `?period=${encodeURIComponent(period)}` : ''
    api(`/api/v1/commcalc/mr-bracket-projection${q}`)
      .then((r: Payload) => { if (live) { setData({ ...EMPTY, ...(r || {}) }); setErr('') } })
      .catch((e: unknown) => {
        if (!live) return
        setErr(e instanceof Error ? e.message : String(e))
        setData(EMPTY)
      })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [period])

  // Each location's placement, one line per activation quarter, so the reader can see the SAME
  // location in two bands at once. That is the claim of the screen and it has to be visible.
  const placements = Object.entries(data.brackets || {}).flatMap(([loc, byQuarter]) =>
    Object.entries(byQuarter || {}).map(([quarter, p]) => ({
      location: loc,
      location_label: data.location_labels?.[loc] || loc,
      quarter,
      bracket: p.bracket,
      metric_key: p.metric_key,
      rate: p.rate,
      tried: p.tried || [],
      why: p.why,
    })),
  )

  return (
    <div className="p-6 space-y-6">
      <header className="space-y-1">
        <h1 className="text-xl font-semibold">What this month will pay</h1>
        <p className="text-sm text-gray-600">
          Step 3 of 5. Each activation is priced by the bracket it earned, so one month can hold
          several quarters at once.{' '}
          <a className="text-blue-700 underline" href="/commcalc/mr-bracket-standing">
            Where each location stands
          </a>{' '}
          is the measurement behind these bands.
        </p>
      </header>

      {err && <div className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-800">{err}</div>}
      {loading && <div className="text-sm text-gray-500">Loading…</div>}

      {!loading && (
        <>
          <div className="flex flex-wrap items-center gap-4 text-sm">
            <label>
              <span className="mr-2 text-gray-600">Payment month</span>
              <input type="month" className="rounded border px-2 py-1"
                     value={period || data.period}
                     onChange={e => setPeriod(e.target.value)} />
            </label>
            {data.quarters.length > 0 && (
              <span className="text-gray-700">
                Priced by {data.quarters.length === 1 ? 'the' : ''} {data.quarters.join(' and ')}{' '}
                bracket{data.quarters.length === 1 ? '' : 's'}
              </span>
            )}
          </div>

          {data.notice && (
            <div className="rounded border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
              {data.notice}
            </div>
          )}

          {!data.notice && (
            <>
              <div className="grid gap-3 sm:grid-cols-4">
                <div className="rounded border border-gray-200 bg-gray-50 p-3">
                  <div className="text-xs uppercase text-gray-500">Projected for the month</div>
                  <div className="text-lg font-semibold">{money(data.total)}</div>
                </div>
                <div className="rounded border border-gray-200 bg-gray-50 p-3">
                  <div className="text-xs uppercase text-gray-500">Owed under the agreement</div>
                  <div className="text-lg font-semibold">{money(data.contractual_total)}</div>
                </div>
                <div className="rounded border border-gray-200 bg-gray-50 p-3">
                  <div className="text-xs uppercase text-gray-500">Withdrawable</div>
                  <div className="text-lg font-semibold">{money(data.withdrawable_total)}</div>
                </div>
                <div className="rounded border border-gray-200 bg-gray-50 p-3">
                  <div className="text-xs uppercase text-gray-500">Promise not stated</div>
                  <div className="text-lg font-semibold">{money(data.unstated_total)}</div>
                </div>
              </div>

              {data.note && (
                <div className="rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
                  {data.note}
                </div>
              )}

              {data.unmeasured_locations.length > 0 && (
                <div className="rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
                  No measured retention was found for{' '}
                  {data.unmeasured_locations.map(l => data.location_labels?.[l] || l).join(', ')}.
                  Those activations are NOT in the figure above, and they are not priced at another
                  location&apos;s bracket.
                </div>
              )}

              {data.unpriced_brackets.length > 0 && (
                <div className="rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
                  No rate is declared for{' '}
                  {data.unpriced_brackets.map(p => `${p[0]} (${p[1]})`).join(', ')}, so those cohorts
                  contribute nothing here rather than being priced at the band below.
                </div>
              )}

              <ReportShell
                title="By the quarter that priced it"
                subtitle={`${data.period} · ${data.by_quarter.length} activation quarter${data.by_quarter.length === 1 ? '' : 's'}`}
                filename="projected-commission-by-activation-quarter"
                columns={[
                  { header: 'Activation quarter', field: 'activation_quarter',
                    get: (r: QuarterCell) => r.activation_quarter },
                  { header: 'Brackets', field: 'brackets',
                    get: (r: QuarterCell) => (r.brackets || []).join(', ') || '—' },
                  { header: 'Lines', field: 'count', type: 'number',
                    get: (r: QuarterCell) => r.count },
                  { header: 'Projected', field: 'amount', type: 'number',
                    get: (r: QuarterCell) => r.amount },
                ]}
                rows={data.by_quarter}
              />

              <ReportShell
                title="How each location was placed"
                subtitle="One line per activation quarter — the same location can be in two bands"
                filename="bracket-placement-by-activation-quarter"
                columns={[
                  { header: 'Location', field: 'location_label',
                    get: (r: typeof placements[number]) => r.location_label },
                  { header: 'Activation quarter', field: 'quarter',
                    get: (r: typeof placements[number]) => r.quarter },
                  { header: 'Measured on', field: 'metric_key',
                    get: (r: typeof placements[number]) => r.metric_key || 'No window could be measured' },
                  { header: 'Retention', field: 'rate',
                    get: (r: typeof placements[number]) => pct(r.rate) },
                  { header: 'Bracket', field: 'bracket',
                    get: (r: typeof placements[number]) => r.bracket || '—' },
                  { header: 'Why not the first window', field: 'tried',
                    get: (r: typeof placements[number]) => (r.tried || []).join(' · ') },
                ]}
                rows={placements}
              />

              <ReportShell
                title="Every projected payment"
                subtitle={`${data.rows.length} row${data.rows.length === 1 ? '' : 's'} between ${data.start} and ${data.end}`}
                filename="projected-commission-by-day"
                columns={[
                  { header: 'Expected', field: 'date', get: (r: Row) => r.date },
                  { header: 'Location', field: 'location_label', get: (r: Row) => r.location_label },
                  { header: 'Activated', field: 'activation_date', get: (r: Row) => r.activation_date },
                  { header: 'Activation quarter', field: 'activation_quarter',
                    get: (r: Row) => r.activation_quarter },
                  { header: 'Bracket', field: 'bracket', get: (r: Row) => r.bracket || '—' },
                  { header: 'Month of the ladder', field: 'rung', type: 'number',
                    get: (r: Row) => r.rung },
                  { header: 'Lines', field: 'count', type: 'number', get: (r: Row) => r.count },
                  { header: 'Amount', field: 'amount', type: 'number', get: (r: Row) => r.amount },
                ]}
                rows={data.rows}
              />

              {data.spread_note && (
                <p className="text-xs text-gray-500">{data.spread_note}</p>
              )}
            </>
          )}

          <nav className="border-t pt-4 text-sm">
            <a className="text-blue-700 underline" href="/commcalc/mr-bracket-standing">
              ← Back: where each location stands
            </a>
          </nav>
        </>
      )}
    </div>
  )
}
