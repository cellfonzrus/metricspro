'use client'
import { useEffect, useMemo, useState } from 'react'
import { api } from '@/lib/client'
import ReportShell from '@/components/ReportShell'

// SCREEN 2 OF 5 — WHERE EACH LOCATION STANDS (index §COMMCALC-145.2).
//
// OWNER ASK 2027-01-01: "a report linking the 7mr and 4 Mr for each of the previous quarters as
// defined in the manual to asses the projected commision for a given month".
//
// ONE QUARTER, AND IT SAYS WHETHER THAT QUARTER IS SETTLED. Two quarters were once shown side by
// side in a spreadsheet for this account and were read as one figure — a location's decided
// retention beside the payments needed in a different, still-open quarter. The owner read it as
// "why do we need 55 payments to catch up 0.7%" and was right to. So this screen shows ONE quarter,
// with the date it closes, the dates it prices, and whether its number can still move.
//
// NOTHING HERE IS COMPUTED IN THE BROWSER. The ratio, the bracket and the distance to the next band
// all arrive resolved, from the same three functions Screens 3, 4 and 5 read, so no two screens can
// disagree about a location's standing.
//
// THE FALLBACK IS AN ORDER, AND THE PAGE SHOWS WHY. When a location is measured on its second
// metric, the reason its first window was skipped is printed beside it. "Measured on the other
// metric" with no reason is an assertion a reader cannot check.
//
// NOTHING DECLARED, NOTHING LOADED, AND NOTHING BUILT ARE THREE DIFFERENT FACTS and each gets its
// own sentence from the server. None of them is ever rendered as "every location is in the bottom
// bracket", which would be a far more alarming claim and a false one.
//
// RULE TWO: no carrier, tenant, metric or bracket name is written here. All of them are data.

type Row = {
  location: string; location_label: string
  metric_key: string | null
  numerator: number | null; denominator: number | null
  rate: number | null; bracket: string | null
  months: { year: number; month: number }[]
  next_bracket: string | null; next_floor: number | null; lines_short: number | null
  fallback_why: string[]
  why: string
}
type Payload = {
  org_id: string; as_of: string; year: number; quarter: number
  store_size_key: string; store_sizes: string[]
  rows: Row[]
  quarter_ends: string; applies_from: string; applies_to: string
  decided: boolean | null
  notice: string
}

const EMPTY: Payload = {
  org_id: '', as_of: '', year: 0, quarter: 0, store_size_key: '', store_sizes: [],
  rows: [], quarter_ends: '', applies_from: '', applies_to: '', decided: null, notice: '',
}

const MONTHS = ['', 'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December']

function dayLabel(iso: string) {
  if (!iso) return '—'
  const [y, m, d] = iso.split('-').map(Number)
  return `${d} ${MONTHS[m] || m} ${y}`
}

function pct(v: number | null) {
  return v === null || v === undefined ? '—' : `${(v * 100).toFixed(1)}%`
}

export default function MrBracketStandingPage() {
  const [data, setData] = useState<Payload>(EMPTY)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [quarter, setQuarter] = useState('')

  useEffect(() => {
    let live = true
    const q = quarter ? `?year=${quarter.split('-')[0]}&quarter=${quarter.split('-')[1]}` : ''
    api(`/api/v1/commcalc/mr-bracket-standing${q}`)
      .then((r: Payload) => { if (live) { setData({ ...EMPTY, ...(r || {}) }); setErr('') } })
      .catch((e: unknown) => {
        if (!live) return
        setErr(e instanceof Error ? e.message : String(e))
        setData(EMPTY)
      })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [quarter])

  // The four most recent quarters, offered as a picker. The LIST is a calendar fact; which of them
  // is decided is the server's answer, never this component's.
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
        <h1 className="text-xl font-semibold">Where each location stands</h1>
        <p className="text-sm text-gray-600">
          Step 2 of 5. Which window governs each location, what it measured, and how far it is from
          the band above. <a className="text-blue-700 underline" href="/commcalc/mr-bracket">
            The grid and the rule
          </a> explain the brackets themselves.
        </p>
      </header>

      {err && <div className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-800">{err}</div>}
      {loading && <div className="text-sm text-gray-500">Loading…</div>}

      {!loading && (
        <>
          <div className="flex flex-wrap items-center gap-4 text-sm">
            <label>
              <span className="mr-2 text-gray-600">Quarter measured</span>
              <select className="rounded border px-2 py-1" value={quarter || `${data.year}-${data.quarter}`}
                      onChange={e => setQuarter(e.target.value)}>
                {choices.map(c => (
                  <option key={c} value={c}>{c.split('-')[0]} Q{c.split('-')[1]}</option>
                ))}
              </select>
            </label>
            {data.decided !== null && (
              <span className={data.decided ? 'text-gray-700' : 'text-amber-700'}>
                {data.decided
                  ? `Decided — closed ${dayLabel(data.quarter_ends)}`
                  : `Still open until ${dayLabel(data.quarter_ends)}, so these numbers can still rise`}
              </span>
            )}
          </div>

          {data.applies_from && (
            <div className="rounded border border-gray-200 bg-gray-50 p-3 text-sm text-gray-800">
              Whatever this quarter settles at prices activations from{' '}
              <b>{dayLabel(data.applies_from)}</b> to <b>{dayLabel(data.applies_to)}</b>. It does not
              change what is being paid today.
            </div>
          )}

          {data.notice && (
            <div className="rounded border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
              {data.notice}
            </div>
          )}

          {!data.notice && (
            <ReportShell
              title="Standing by location"
              subtitle={`${data.rows.length} location${data.rows.length === 1 ? '' : 's'} · ${data.year} Q${data.quarter}`}
              filename="replenishment-standing-by-location"
              columns={[
                { header: 'Location', field: 'location_label', get: (r: Row) => r.location_label },
                { header: 'Measured on', field: 'metric_key',
                  get: (r: Row) => r.metric_key || 'No window could be measured' },
                { header: 'Months measured', field: 'months',
                  get: (r: Row) => (r.months || []).map(m => `${MONTHS[m.month]} ${m.year}`).join(', ') },
                { header: 'Kept paying', field: 'numerator', type: 'number',
                  get: (r: Row) => (r.numerator === null ? '—' : r.numerator) },
                { header: 'Out of', field: 'denominator', type: 'number',
                  get: (r: Row) => (r.denominator === null ? '—' : r.denominator) },
                { header: 'Retention', field: 'rate', get: (r: Row) => pct(r.rate) },
                { header: 'Bracket', field: 'bracket', get: (r: Row) => r.bracket || '—' },
                { header: 'Next bracket up', field: 'next_bracket',
                  get: (r: Row) => r.next_bracket || 'Already the top band' },
                { header: 'Lines short of it', field: 'lines_short', type: 'number',
                  get: (r: Row) => (r.lines_short === null ? '—' : r.lines_short) },
                { header: 'Why not the first window', field: 'fallback_why',
                  get: (r: Row) => (r.fallback_why || []).join(' · ') },
              ]}
              rows={data.rows}
            />
          )}

          <nav className="border-t pt-4 text-sm">
            <a className="text-blue-700 underline" href="/commcalc/mr-bracket-projection">
              Next: what will that pay us? →
            </a>
          </nav>
        </>
      )}
    </div>
  )
}
