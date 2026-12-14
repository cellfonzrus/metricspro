'use client'
import { useCallback, useEffect, useState } from 'react'
import { api } from '@/lib/client'
import ReportShell from '@/components/ReportShell'

// PER-UNIT SPIFFS — how many units each rep was paid for, and WHICH RECORD said so
// (owner 2026-12-14, index §COMMCALC-125).
//
// THE ONE THING THIS SCREEN MUST NOT DO IS PRINT A ZERO WHEN IT MEANS "NOBODY COULD ANSWER".
// A per-unit spiff may be counted from the store's own sales report or from what the rep typed at
// closing, and the two can disagree — that is the whole reason the record is declared. A spiff that
// NOTHING could answer (the report holds no row for that person and nobody declared the category)
// pays 0.00, and showing that as a measured zero would read as "we checked and they sold none". So
// the record travels with every figure and the unanswered rows say so in words. Same posture as
// /commcalc/zero-sales and /commcalc/carrier-vs-pay; this screen adds no third notion of "no data".
//
// RULE FOUR (exports) + RULE FIVE (filters) — the table renders through ReportShell, so the standard
// rep / store / market / month filter bar, grouping, Excel / PDF / print and the 📤 Send bar all come
// for free and respect the ACTIVE filters.
//
// DUPLICATE CHECK: this is not a second commission report and it recomputes nothing. The endpoint
// serves `GET /commcalc/commissions/{period}` — the one read every Rep Incentive surface goes
// through — and only flattens the record the engine already stamped, so this screen can never
// disagree with the Rep Incentive report about what a rep was paid.
//
// RULE TWO: no carrier, tenant, product, plan or store name appears here. Every spiff name, record,
// rate and store code is DATA, rendered from the payload.

type Row = {
  period: string; rep: string; store: string; market: string; spiff: string
  units: number | null; record: string; record_key: string; source: string
  rate: number | null; amount: number | null; why: string
}
type Payload = { period: string; rows: Row[]; reps: number; paid: number; unanswered: number; notice: string }

const EMPTY: Payload = { period: '', rows: [], reps: 0, paid: 0, unanswered: 0, notice: '' }

function thisMonth(): string {
  const d = new Date()
  return `${d.toLocaleString('en-US', { month: 'long' })} ${d.getFullYear()}`
}

export default function SpiffUnitsPage() {
  const [period, setPeriod] = useState(thisMonth())
  const [data, setData] = useState<Payload>(EMPTY)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')

  // THE EFFECT SETS NO STATE SYNCHRONOUSLY — the house pattern (see report-arrivals): the request is
  // started in the effect body and every setState happens in a .then/.catch/.finally, guarded by
  // `live` so a period changed mid-flight cannot be answered by the request it replaced. Showing the
  // spinner is the BUTTON'S job, because a press is an event and an event may set state at once.
  // `reload` is bumped by Refresh so the same period can be asked again.
  const [reload, setReload] = useState(0)
  useEffect(() => {
    let live = true
    api(`/api/v1/commcalc/spiff-units/${encodeURIComponent(period)}`)
      .then((r: Payload) => { if (live) { setData({ ...EMPTY, ...(r || {}) }); setErr('') } })
      .catch((e: unknown) => {
        if (!live) return
        setErr(e instanceof Error ? e.message : String(e))
        setData(EMPTY)
      })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [period, reload])

  const refresh = useCallback(() => { setLoading(true); setErr(''); setReload(n => n + 1) }, [])
  const changePeriod = useCallback((next: string) => { setLoading(true); setPeriod(next) }, [])

  const rows = data.rows || []
  // AN UNANSWERED ROW IS NOT A MEASURED ZERO, so it is counted and named rather than left to look
  // like one more rep who sold nothing.
  const unanswered = data.unanswered || 0

  return (
    <div style={{ padding: 20, maxWidth: 1400, margin: '0 auto' }}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', marginBottom: 14 }}>
        <h1 style={{ fontSize: 20, fontWeight: 800, margin: 0 }}>Per-unit spiffs</h1>
        <input
          aria-label="Month"
          value={period}
          onChange={e => changePeriod(e.target.value)}
          placeholder="December 2026"
          style={{ padding: '7px 10px', borderRadius: 8, border: '1px solid var(--border)',
                   fontSize: 13, background: 'var(--surface)', minWidth: 170 }}
        />
        <button className="btn" onClick={refresh} disabled={loading}>{loading ? 'Loading…' : 'Refresh'}</button>
      </div>

      {err && <div className="card" style={{ padding: 12, marginBottom: 12, color: 'var(--red)' }}>{err}</div>}

      {loading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}><div className="spinner" /></div>
      ) : (
        <ReportShell
          title="Per-unit spiffs"
          subtitle={`${data.period || period} · ${rows.length} line${rows.length === 1 ? '' : 's'} · ${data.reps} rep${data.reps === 1 ? '' : 's'} · $${(data.paid || 0).toFixed(2)} paid`}
          notice={data.notice || (unanswered
            ? `${unanswered} declared spiff line${unanswered === 1 ? '' : 's'} could not be answered by either record, so ${unanswered === 1 ? 'it' : 'they'} paid nothing. That is not a measured zero — the reason is on each row.`
            : '')}
          noticeTone={data.notice || unanswered ? 'warn' : 'info'}
          filename={`per-unit-spiffs-${(data.period || period).replace(/\s+/g, '-').toLowerCase()}`}
          columns={[
            { header: 'Month', field: 'period', role: 'month', get: (r: Row) => r.period },
            { header: 'Rep', field: 'rep', role: 'rep', get: (r: Row) => r.rep },
            { header: 'Store', field: 'store', role: 'store', get: (r: Row) => r.store },
            { header: 'Market', field: 'market', get: (r: Row) => r.market || '—' },
            { header: 'Spiff', field: 'spiff', get: (r: Row) => r.spiff },
            { header: 'Units', field: 'units', type: 'number',
              // A spiff nothing answered has NO number, and the word says so rather than a 0 that
              // reads as a count somebody took.
              get: (r: Row) => (r.record_key === 'none' ? 'not measured' : r.units) },
            { header: 'Counted from', field: 'record', get: (r: Row) => r.record },
            { header: 'Declared source', field: 'source', get: (r: Row) => r.source || '—' },
            { header: 'Rate', field: 'rate', type: 'money', get: (r: Row) => r.rate },
            { header: 'Paid', field: 'amount', type: 'money', get: (r: Row) => r.amount },
            { header: 'Why', field: 'why', get: (r: Row) => r.why || '' },
          ]}
          rows={rows}
          defaultGroupBy="rep"
          compact
          stickyHeader
        />
      )}
    </div>
  )
}
