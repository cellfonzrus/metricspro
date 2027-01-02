'use client'
import { useEffect, useState } from 'react'
import { api } from '@/lib/client'
import ReportShell from '@/components/ReportShell'
import BracketGrid, { BracketGridRow } from '@/components/commcalc/BracketGrid'

// SCREEN 4 OF 5 — HOW MANY PAYMENTS REACH THE BAND YOU WANT (index §COMMCALC-145.4).
//
// OWNER ASK 2027-01-01: "then we need a report to asses how many customers to contact or make those.
// Bill payments to be in the deisered bracket as defined by the user the bracket grid be shown on
// top of the page for thr user to understand".
//
// THE GRID IS AT THE TOP, AND IT IS THE SAME GRID. Rendered by the one component Screen 1 also
// dereferences, with the band being aimed at marked on it — two tables rendering one declaration
// would drift, and the day a column is added to the declaration only one of them would grow.
//
// THE PAYMENTS ARE NOT THE LINES, AND THE PAGE SHOWS ITS WORKING. A line already several
// replenishments in needs fewer payments than one that has made a single payment, so the cheapest
// path takes the deepest lines first. The per-depth breakdown is printed beside the payment count,
// so a reader can check the number rather than take it.
//
// A LINE THE MONTHS HAVE RUN OUT ON IS NAMED, NOT COUNTED. A replenishment happens once a month, so
// a line five payments short with three months left cannot get there at any price. Including it
// would put a figure on a plan nobody can execute, which reads as a plan.
//
// NO COST UNTIL YOU GIVE A PRICE. The platform does not know what a replenishment costs here and
// will not invent one. The price is an input on this page; with none, the payments show and the cost
// is blank — never 0.00, which reads as free.
//
// RULE TWO: no carrier, tenant, metric or bracket name is written here. All of them are data.

type Row = {
  location: string; location_label: string
  metric_key: string | null
  numerator_now: number | null; numerator_needed: number | null; denominator: number | null
  lines_short: number | null; payments_needed: number | null
  by_depth: Record<string, number>
  unreachable_lines: number
  reachable: boolean; already_there: boolean
  cost: number | null
  why: string
}
type Payload = {
  org_id: string; as_of: string; year: number; quarter: number
  store_size_key: string; store_sizes: string[]
  grid: BracketGridRow[]
  target_bracket: string; brackets_offered: string[]
  rows: Row[]
  price_per_payment: number | null
  months_left: number | null
  quarter_ends: string
  totals: { payments: number | null; cost: number | null; lines: number | null }
  // What the band would pay for one month, from the SAME composer Screen 3 uses, run twice: once as
  // the measurement stands and once with every location priced at the target. Null when nothing
  // could be priced — which is not a gain of nothing.
  what_if: {
    month_start: string; month_end: string; priced_at_bracket: string
    standing_total: number | null; at_target_total: number | null; gain: number | null
  } | null
  notice: string
}

const EMPTY: Payload = {
  org_id: '', as_of: '', year: 0, quarter: 0, store_size_key: '', store_sizes: [], grid: [],
  target_bracket: '', brackets_offered: [], rows: [], price_per_payment: null, months_left: null,
  quarter_ends: '', totals: { payments: null, cost: null, lines: null }, what_if: null,
  notice: '',
}

function money(v: number | null) {
  if (v === null || v === undefined) return '—'
  return v.toLocaleString(undefined, { style: 'currency', currency: 'USD' })
}

function num(v: number | null) {
  return v === null || v === undefined ? '—' : v.toLocaleString()
}

function depthLabel(byDepth: Record<string, number>) {
  const keys = Object.keys(byDepth || {}).sort((a, b) => Number(a) - Number(b))
  if (!keys.length) return '—'
  return keys.map(k => `${byDepth[k]} line${byDepth[k] === 1 ? '' : 's'} × ${k}`).join(' · ')
}

export default function MrBracketPlanPage() {
  const [data, setData] = useState<Payload>(EMPTY)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [target, setTarget] = useState('')
  const [price, setPrice] = useState('')
  const [quarter, setQuarter] = useState('')

  useEffect(() => {
    let live = true
    const q = new URLSearchParams()
    if (quarter) { q.set('year', quarter.split('-')[0]); q.set('quarter', quarter.split('-')[1]) }
    if (target) q.set('target_bracket', target)
    if (price) q.set('price_per_payment', price)
    const qs = q.toString()
    api(`/api/v1/commcalc/mr-bracket-plan${qs ? `?${qs}` : ''}`)
      .then((r: Payload) => { if (live) { setData({ ...EMPTY, ...(r || {}) }); setErr('') } })
      .catch((e: unknown) => {
        if (!live) return
        setErr(e instanceof Error ? e.message : String(e))
        setData(EMPTY)
      })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [target, price, quarter])

  const choices: string[] = []
  {
    let y = data.year || new Date().getFullYear()
    let q = data.quarter || 1
    for (let i = 0; i < 4; i++) {
      choices.push(`${y}-${q}`)
      q -= 1
      if (q === 0) { q = 4; y -= 1 }
    }
  }

  return (
    <div className="p-6 space-y-6">
      <header className="space-y-1">
        <h1 className="text-xl font-semibold">Getting to the bracket you want</h1>
        <p className="text-sm text-gray-600">
          Step 4 of 5. How many replenishment payments each location needs to reach a band you
          choose, which of them can still arrive in time, and what that costs.{' '}
          <a className="text-blue-700 underline" href="/commcalc/mr-bracket-projection">
            What this month will pay
          </a>{' '}
          shows what each band is worth.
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
          {/* THE GRID, AT THE TOP, as the owner asked — the same component Screen 1 renders, with
              the band being aimed at marked on it. */}
          <BracketGrid rows={data.grid.filter(g => !data.store_size_key
            || g.store_size_key === data.store_size_key)}
            sizeKey={data.store_size_key} highlight={target || data.target_bracket} />

          <div className="flex flex-wrap items-end gap-4 text-sm">
            <label>
              <span className="mr-2 block text-gray-600">Quarter measured</span>
              <select className="rounded border px-2 py-1"
                      value={quarter || `${data.year}-${data.quarter}`}
                      onChange={e => setQuarter(e.target.value)}>
                {choices.map(c => (
                  <option key={c} value={c}>{c.split('-')[0]} Q{c.split('-')[1]}</option>
                ))}
              </select>
            </label>
            <label>
              <span className="mr-2 block text-gray-600">Band you want</span>
              <select className="rounded border px-2 py-1" value={target || data.target_bracket}
                      onChange={e => setTarget(e.target.value)}>
                {data.brackets_offered.map(b => <option key={b} value={b}>{b}</option>)}
              </select>
            </label>
            <label>
              <span className="mr-2 block text-gray-600">What one payment costs you</span>
              <input className="w-32 rounded border px-2 py-1" inputMode="decimal"
                     placeholder="no price given" value={price}
                     onChange={e => setPrice(e.target.value)} />
            </label>
            {data.months_left !== null && (
              <span className={data.months_left > 0 ? 'text-gray-700' : 'text-amber-700'}>
                {data.months_left > 0
                  ? `${data.months_left} month${data.months_left === 1 ? '' : 's'} left in this quarter`
                  : 'This quarter has closed — nothing can still be added to it'}
              </span>
            )}
          </div>

          {data.price_per_payment === null && (
            <div className="rounded border border-gray-200 bg-gray-50 p-3 text-sm text-gray-800">
              No price has been given, so the payments below are counted and nothing is costed. Enter
              what one replenishment costs you to see the cost — it is not a figure this platform
              knows.
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-3">
            <div className="rounded border border-gray-200 bg-gray-50 p-3">
              <div className="text-xs uppercase text-gray-500">Lines short, in total</div>
              <div className="text-lg font-semibold">{num(data.totals.lines)}</div>
            </div>
            <div className="rounded border border-gray-200 bg-gray-50 p-3">
              <div className="text-xs uppercase text-gray-500">Payments to make</div>
              <div className="text-lg font-semibold">{num(data.totals.payments)}</div>
            </div>
            <div className="rounded border border-gray-200 bg-gray-50 p-3">
              <div className="text-xs uppercase text-gray-500">What that costs</div>
              <div className="text-lg font-semibold">{money(data.totals.cost)}</div>
            </div>
          </div>

          {/* THE DECISION NUMBER, AND THE TWO HALVES OF IT ARE NOT THE SAME KIND OF MONEY: the cost
              above is paid ONCE and the gain below repeats every month the band governs. They are
              never netted here, because netting them would answer a question nobody asked. */}
          {data.what_if && (
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="rounded border border-gray-200 bg-white p-3">
                <div className="text-xs uppercase text-gray-500">
                  A month as it stands ({data.what_if.month_start} to {data.what_if.month_end})
                </div>
                <div className="text-lg font-semibold">{money(data.what_if.standing_total)}</div>
              </div>
              <div className="rounded border border-gray-200 bg-white p-3">
                <div className="text-xs uppercase text-gray-500">
                  The same month at {data.what_if.priced_at_bracket}
                </div>
                <div className="text-lg font-semibold">{money(data.what_if.at_target_total)}</div>
              </div>
              <div className="rounded border border-gray-200 bg-white p-3">
                <div className="text-xs uppercase text-gray-500">The difference, every month</div>
                <div className="text-lg font-semibold">{money(data.what_if.gain)}</div>
              </div>
            </div>
          )}

          <ReportShell
            title="What each location needs"
            subtitle={`Aiming at ${target || data.target_bracket} · ${data.year} Q${data.quarter}`}
            filename="replenishment-plan-by-location"
            columns={[
              { header: 'Location', field: 'location_label', get: (r: Row) => r.location_label },
              { header: 'Measured on', field: 'metric_key',
                get: (r: Row) => r.metric_key || 'No window could be measured' },
              { header: 'Kept paying now', field: 'numerator_now', type: 'number',
                get: (r: Row) => (r.numerator_now === null ? '—' : r.numerator_now) },
              { header: 'Needs to be', field: 'numerator_needed', type: 'number',
                get: (r: Row) => (r.numerator_needed === null ? '—' : r.numerator_needed) },
              { header: 'Out of', field: 'denominator', type: 'number',
                get: (r: Row) => (r.denominator === null ? '—' : r.denominator) },
              { header: 'Lines short', field: 'lines_short', type: 'number',
                get: (r: Row) => (r.lines_short === null ? '—' : r.lines_short) },
              { header: 'Payments to make', field: 'payments_needed', type: 'number',
                get: (r: Row) => (r.payments_needed === null ? '—' : r.payments_needed) },
              { header: 'Made up of', field: 'by_depth', get: (r: Row) => depthLabel(r.by_depth) },
              { header: 'Cannot arrive in time', field: 'unreachable_lines', type: 'number',
                get: (r: Row) => r.unreachable_lines },
              { header: 'Cost', field: 'cost', type: 'number',
                get: (r: Row) => (r.cost === null ? '—' : r.cost) },
              { header: 'Where it stands', field: 'why',
                get: (r: Row) => (r.already_there
                  ? 'Already in this band'
                  : r.reachable ? 'Reachable' : (r.why || 'Out of reach')) },
            ]}
            rows={data.rows}
          />

          <p className="text-xs text-gray-500">
            &ldquo;Made up of&rdquo; is how many lines the plan draws on at each distance — 30 lines ×
            2 means thirty lines that each need two more payments. It is the working behind the
            payment count, so the number can be checked rather than taken.
          </p>

          <nav className="flex justify-between border-t pt-4 text-sm">
            <a className="text-blue-700 underline" href="/commcalc/mr-bracket-projection">
              ← Back: what this month will pay
            </a>
            <a className="text-blue-700 underline" href="/commcalc/mr-bracket">
              The grid and the rule
            </a>
          </nav>
        </>
      )}
    </div>
  )
}
