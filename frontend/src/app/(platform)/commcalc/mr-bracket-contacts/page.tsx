'use client'
import { useEffect, useMemo, useState } from 'react'
import { api } from '@/lib/client'
import ReportShell from '@/components/ReportShell'
import BracketGrid, { BracketGridRow } from '@/components/commcalc/BracketGrid'

// SCREEN 5 OF 5 — WHO TO CONTACT, AND WHAT RECORD SAYS SO (index §COMMCALC-145.5).
//
// OWNER ASK 2027-01-01: "then we need a report to asses how many customers to contact or make those.
// Bill payments to be in the deisered bracket as defined by the user ... the residual payment will
// asses if the payment was made by a certain subscriber, if there is no link right now between the
// two reports to link the phone number to the residual use the reference number for the residual
// paid from the activation month going forward but keep the option of checking the link between the
// two reports if it comes at a later date as that link has to be there somewhere".
//
// THE PAGE STATES ITS GRAIN, AND THE GRAIN IS THE POINT. Where a company's own feed can name a phone
// line, the rows are lines. Where it cannot, the rows are a location and a depth with a count, and
// the page says in words why there are no names and what to ask the carrier for. A list of numbers
// invented from a join nobody can stand behind would be a call to the wrong person.
//
// THE COUNTS ARE SCREEN 4's OWN. Nothing is recounted here, so the two screens cannot tell the same
// person different numbers.
//
// RULE TWO: no carrier, tenant, metric or bracket name is written here. All of them are data.

type Row = {
  location: string; grain: string; depth: number | null
  lines: number; payments_each: number | null; payments: number
  evidence: string; why: string | null
}
type Payload = {
  org_id: string; as_of: string; year: number; quarter: number
  store_size_key: string; store_sizes: string[]
  grid: BracketGridRow[]
  target_bracket: string; brackets_offered: string[]
  rows: Row[]
  grain: string; why_no_names: string
  lines: number | null; payments: number | null
  months_left: number | null; quarter_ends: string
  notice: string
}

const EMPTY: Payload = {
  org_id: '', as_of: '', year: 0, quarter: 0, store_size_key: '', store_sizes: [], grid: [],
  target_bracket: '', brackets_offered: [], rows: [], grain: '', why_no_names: '',
  lines: null, payments: null, months_left: null, quarter_ends: '', notice: '',
}

function num(v: number | null | undefined) {
  return v === null || v === undefined ? '—' : v.toLocaleString()
}

export default function MrBracketContactsPage() {
  const [data, setData] = useState<Payload>(EMPTY)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [target, setTarget] = useState('')
  const [quarter, setQuarter] = useState('')

  useEffect(() => {
    let live = true
    // No setState here: the initial state already says "loading" and the fetch clears it. Setting it
    // synchronously inside the effect cascades a render, which the lint rule names and the sibling
    // screens of this workflow avoid the same way.
    const p = new URLSearchParams()
    if (target) p.set('target_bracket', target)
    if (quarter) {
      const [y, q] = quarter.split('-')
      p.set('year', y); p.set('quarter', q)
    }
    const qs = p.toString()
    api(`/api/v1/commcalc/mr-bracket-contacts${qs ? `?${qs}` : ''}`)
      .then((r: Payload) => { if (live) { setData({ ...EMPTY, ...(r || {}) }); setErr('') } })
      .catch((e: unknown) => {
        if (!live) return
        setErr(e instanceof Error ? e.message : String(e))
        setData(EMPTY)
      })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [target, quarter])

  const choices = useMemo(() => {
    const out: string[] = []
    let y = data.year || new Date().getFullYear()
    let q = data.quarter || 1
    for (let i = 0; i < 4; i++) {
      out.push(`${y}-${q}`)
      q -= 1
      if (q === 0) { q = 4; y -= 1 }
    }
    return out
  }, [data.year, data.quarter])

  return (
    <div className="p-6 space-y-6">
      <header className="space-y-1">
        <h1 className="text-xl font-semibold">Who to contact</h1>
        <p className="text-sm text-gray-600">
          Step 5 of 5. The people behind the payments{' '}
          <a className="text-blue-700 underline" href="/commcalc/mr-bracket-plan">
            the plan
          </a>{' '}
          asks for, at the grain this company&rsquo;s own records can stand behind.
        </p>
      </header>

      {err && <div className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-800">{err}</div>}
      {loading && <div className="text-sm text-gray-500">Loading…</div>}

      {/* THE REASON THERE ARE NO NAMES IS PRINTED WHETHER OR NOT THE REST COULD BE WORKED OUT.
          Both absences can hold at once, and neither stands in for the other. */}
      {!loading && data.why_no_names && (
        <div className="rounded border border-slate-300 bg-slate-50 p-4 text-sm text-slate-800">
          <div className="mb-1 font-medium">Why this list counts lines instead of naming them</div>
          {data.why_no_names}
        </div>
      )}

      {!loading && data.notice && (
        <div className="rounded border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
          {data.notice}
        </div>
      )}

      {!loading && !data.notice && (
        <>
          {/* The same grid component every screen of this workflow renders, with the band being
              aimed at marked on it. */}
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
            <div className="text-gray-600">
              <span className="block">Months left in this quarter</span>
              <span className="text-lg font-semibold text-gray-900">{num(data.months_left)}</span>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded border border-gray-200 bg-gray-50 p-3">
              <div className="text-xs uppercase text-gray-500">Lines to reach</div>
              <div className="text-lg font-semibold">{num(data.lines)}</div>
            </div>
            <div className="rounded border border-gray-200 bg-gray-50 p-3">
              <div className="text-xs uppercase text-gray-500">Payments between them</div>
              <div className="text-lg font-semibold">{num(data.payments)}</div>
            </div>
          </div>

          <ReportShell
            title="Who to contact, by location"
            subtitle={`Aiming at ${target || data.target_bracket} · ${data.year} Q${data.quarter}`}
            filename="who-to-contact"
            columns={[
              { header: 'Location', field: 'location', get: (r: Row) => r.location },
              { header: 'Payments this line still needs', field: 'depth', type: 'number',
                get: (r: Row) => (r.depth === null ? '—' : r.depth) },
              { header: 'Lines', field: 'lines', type: 'number', get: (r: Row) => r.lines },
              { header: 'Payments', field: 'payments', type: 'number',
                get: (r: Row) => r.payments },
              // EVERY COUNT SHOWS WHAT BACKS IT, and a row that needs nobody says which of the two
              // kinds of nobody it is — already there, or out of months.
              { header: 'What says so', field: 'evidence',
                get: (r: Row) => r.why || r.evidence || '—' },
            ]}
            rows={data.rows}
          />
        </>
      )}
    </div>
  )
}
