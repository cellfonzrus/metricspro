'use client'
// REGISTER X & Z REPORTS (index §POS-27).
//
// Owner 2026-12-19: *"a proper x report and a z report be generated with tender couns etc as a
// regular pos system does"*.
//
// NO ARITHMETIC HERE. Every figure is the server's, from the one home that owns the shape of a
// register's day (`backend/app/modules/pos/register_report.py`, over `register_count`'s sheet). This
// page does not subtract a count from an expectation, does not decide what "short" means and does
// not word a sentence — a second answer to a money question on a screen is the duplicate defect the
// house rules forbid, and a till report is exactly where one would be easy to write.
//
// ★ A BLANK IS NOT A ZERO. ★ A session nothing was counted on carries `variance_total: null`, and
// this page renders nothing for it rather than 0.00 — a reader must not be handed a figure they
// could total into a day that was never counted (§POS-23's lesson, on a surface this time).
//
// RULE FOUR (exports) — it renders through ReportShell, so Excel / PDF / print and 📤 Send by email
// or WhatsApp come for free and respect the ACTIVE filters.
// RULE FIVE (filters) — store, market and date all exist for a register session, so they are the
// standard ones; nothing is invented beyond them.
import { useEffect, useMemo, useState } from 'react'
import DateField from '@/components/DateField'
import ReportShell from '@/components/ReportShell'
import { api } from '@/lib/client'

type Row = {
  session_id: string; store_code: string | null; register_number: number | null
  opened_at: string | null; closed_at: string | null; status: string | null; opened_by: string | null
  opening_float: number; drawer_expected: number
  expected_total: number; counted_total: number; variance_total: number | null
  over_short: string | null; counted_all: boolean; tenders_recorded: boolean
  sales: number; gross: number; tax: number; net: number; discounts: number
  cash: number; card: number; other: number; unclassed: number; unclassed_keys: string[]
  sentence: string
}

type TenderRow = {
  key: string; label: string; countable: boolean; in_drawer: boolean
  expected: number; counted: number | null; variance: number | null; over_short: string | null
}

type Doc = {
  kind: string; final: boolean; opening_float: number; drawer_expected: number
  variance_total: number; over_short: string | null; sentence: string
  closed?: boolean; tenders_recorded?: boolean
  tenders: { rows: TenderRow[]; expected_total: number; counted_total: number
             variance_total: number; counted_all: boolean
             unrecognised: { key: string; amount: number }[] }
  legs: { cash: number; card: number; other: number; unclassed: number; unclassed_keys: string[] }
  sales: { sales: number; gross: number; tax: number; net: number; discounts: number
           average_sale: number; voids: number; voided_value: number
           refunds: number; refunded_value: number }
  session: { store_code?: string | null; register_number?: number | null; opened_at?: string | null }
}

const money = (v: number | null | undefined) =>
  v === null || v === undefined ? '—' : `$${Number(v).toFixed(2)}`
const day = (v: string | null | undefined) => (v || '').slice(0, 10)
const clock = (v: string | null | undefined) => (v || '').slice(11, 16)

export default function RegisterReportsPage() {
  const [rows, setRows] = useState<Row[]>([])
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [busy, setBusy] = useState(true)
  const [err, setErr] = useState('')
  const [doc, setDoc] = useState<Doc | null>(null)
  const [docBusy, setDocBusy] = useState(false)
  /** Which session the open document belongs to, so the X ⇄ Z toggle asks about the same register
   *  rather than the row the cursor happens to be over. */
  const [session, setSession] = useState('')

  // The load lives INSIDE the effect, with a liveness flag — the house pattern on every report page
  // here. Calling a `useCallback` that begins with `setBusy(true)` from an effect body sets state
  // synchronously during the effect, which is the cascade the lint ratchet forbids; it also lets a
  // slow first request overwrite a newer one when the dates change twice.
  const [reloads, setReloads] = useState(0)
  useEffect(() => {
    let alive = true
    void (async () => {
      try {
        const p = new URLSearchParams()
        if (from) p.set('date_from', from)
        if (to) p.set('date_to', to)
        const r = await api(`/api/v1/pos/register/day-reports?${p}`)
        if (!alive) return
        setRows((r.sessions || []) as Row[])
        setErr('')
      } catch (e: unknown) {
        if (!alive) return
        setRows([])
        setErr(`Could not load the register reports: ${e instanceof Error ? e.message : 'unknown error'}`)
      } finally {
        if (alive) setBusy(false)
      }
    })()
    return () => { alive = false }
  }, [from, to, reloads])

  /** Open the X or the Z for one session. Both are READS — neither closes a drawer, which is why a
   *  manager may take an X at any hour and a Z on a register that is still open. */
  async function open(kind: 'x' | 'z', sessionId: string) {
    setDocBusy(true); setErr(''); setSession(sessionId)
    try {
      setDoc(await api(`/api/v1/pos/register/${kind}-report?session_id=${encodeURIComponent(sessionId)}`) as Doc)
    } catch (e: unknown) {
      setErr(`Could not open the ${kind.toUpperCase()} report: ${e instanceof Error ? e.message : 'unknown error'}`)
    } finally {
      setDocBusy(false)
    }
  }

  const totals = useMemo(() => ({
    sessions: rows.length,
    open: rows.filter(r => !r.closed_at).length,
    short: rows.filter(r => r.over_short === 'short').length,
    uncounted: rows.filter(r => r.variance_total === null).length,
  }), [rows])

  return (
    <div style={{ padding: 20 }}>
      <h1 style={{ fontSize: 20, fontWeight: 800, marginBottom: 4 }}>Register X &amp; Z reports</h1>
      <p style={{ fontSize: 12.5, color: 'var(--text2)', marginBottom: 14, maxWidth: 760 }}>
        One row per register session. An <strong>X</strong> says what the drawer should hold right now
        and counts nothing; a <strong>Z</strong> is the counted close. Both are reads — neither closes
        a register, so you can take an X at any hour.
      </p>

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'flex-end', marginBottom: 14 }}>
        <label style={{ fontSize: 11.5, color: 'var(--text2)' }}>From{' '}
          <DateField value={from} onChange={e => setFrom(e.target.value)} />
        </label>
        <label style={{ fontSize: 11.5, color: 'var(--text2)' }}>To{' '}
          <DateField value={to} onChange={e => setTo(e.target.value)} />
        </label>
        <button className="btn btn-secondary" onClick={() => setReloads(n => n + 1)} disabled={busy}>
          {busy ? 'Loading…' : 'Refresh'}
        </button>
      </div>

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 14 }}>
        {[
          { label: 'Sessions', value: String(totals.sessions), tone: 'var(--text)' },
          { label: 'Still open', value: String(totals.open), tone: 'var(--text2)' },
          { label: 'Came up short', value: String(totals.short), tone: 'var(--red)' },
          { label: 'Never counted', value: String(totals.uncounted), tone: 'var(--text3)' },
        ].map(c => (
          <div key={c.label} className="card" style={{ padding: '10px 14px', minWidth: 130 }}>
            <div style={{ fontSize: 10.5, color: 'var(--text3)', textTransform: 'uppercase',
              letterSpacing: '0.06em' }}>{c.label}</div>
            <div style={{ fontSize: 18, fontWeight: 800, color: c.tone }}>{c.value}</div>
          </div>
        ))}
      </div>

      {err && (
        <div className="card" style={{ padding: 12, marginBottom: 14, fontSize: 13, color: 'var(--red)' }}>{err}</div>
      )}

      <ReportShell
        title="Register X & Z reports"
        subtitle={`${rows.length} session${rows.length === 1 ? '' : 's'}`
          + `${from || to ? ` · ${from || '…'} → ${to || '…'}` : ''}`}
        filename="pos-register-reports"
        columns={[
          { header: 'Date', field: 'date', type: 'date', role: 'date', get: (r: Row) => day(r.opened_at) },
          { header: 'Store', field: 'store_code', role: 'store', get: (r: Row) => r.store_code || '—' },
          { header: 'Register', field: 'register_number', get: (r: Row) => r.register_number ?? '—' },
          { header: 'Opened', field: 'opened', get: (r: Row) => clock(r.opened_at) || '—' },
          { header: 'Closed', field: 'closed', get: (r: Row) => clock(r.closed_at) || 'still open' },
          { header: 'Opened by', field: 'opened_by', role: 'rep', get: (r: Row) => r.opened_by || '—' },
          { header: 'Sales', field: 'sales', type: 'number', get: (r: Row) => r.sales },
          { header: 'Gross', field: 'gross', type: 'money', money: true, get: (r: Row) => r.gross },
          { header: 'Tax', field: 'tax', type: 'money', money: true, get: (r: Row) => r.tax },
          { header: 'Cash', field: 'cash', type: 'money', money: true, get: (r: Row) => r.cash },
          { header: 'Card', field: 'card', type: 'money', money: true, get: (r: Row) => r.card },
          { header: 'Other', field: 'other', type: 'money', money: true, get: (r: Row) => r.other },
          // An unplaced tender is its own column, never added into Other — the house tender ladder
          // has no class for it and this report does not get to decide one (§POS-27).
          { header: 'Not classed', field: 'unclassed', type: 'money', money: true,
            get: (r: Row) => r.unclassed || null },
          { header: 'Drawer expected', field: 'drawer_expected', type: 'money', money: true,
            get: (r: Row) => r.drawer_expected },
          { header: 'Counted', field: 'counted_total', type: 'money', money: true,
            get: (r: Row) => (r.counted_all || r.counted_total ? r.counted_total : null) },
          // NOT COUNTED SHOWS NO FIGURE: `get` returns null, so the export carries a blank rather
          // than a zero somebody could total.
          { header: 'Over / short', field: 'variance_total', type: 'money', money: true,
            get: (r: Row) => r.variance_total },
          { header: 'Verdict', field: 'over_short',
            get: (r: Row) => r.over_short || (r.counted_all ? '—' : 'not counted') },
        ]}
        rows={rows}
        // A row opens its Z, which is the document a manager wants from a list of closes; the X is
        // one press away inside it. The buttons do NOT live in a column of their own: ReportShell's
        // columns are the EXPORT's data, and a button is not data (rule four).
        onRowClick={(r: Row) => open('z', r.session_id)}
      />

      {doc && (
        <>
        {/* The backdrop is the dialog's SIBLING, not its parent, because the thing that caps its own
            height has to BE the dialog. A page may not answer "how tall may a box holding a table
            be" — TableScrollGuard measures that at runtime for every table on the screen — but a
            dialog's own height is its own business, and this element is the dialog. */}
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', zIndex: 60 }}
          onClick={() => setDoc(null)} />
        <div className="card" style={{ position: 'fixed', zIndex: 61, top: '7vh', left: '50%',
          transform: 'translateX(-50%)', width: 'min(520px, calc(100% - 32px))', maxHeight: '86vh',
          overflowY: 'auto', padding: 18 }} onClick={e => e.stopPropagation()}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
              <h2 style={{ fontSize: 17, fontWeight: 800 }}>
                {doc.kind} report — {doc.session?.store_code || '—'} register {doc.session?.register_number ?? '—'}
              </h2>
              <span style={{ display: 'inline-flex', gap: 6 }}>
                <button className="btn btn-secondary" style={{ fontSize: 11, padding: '3px 9px' }}
                  disabled={docBusy} onClick={() => open(doc.kind === 'X' ? 'z' : 'x', session)}>
                  {doc.kind === 'X' ? 'Show the Z' : 'Show the X'}
                </button>
                <button className="btn btn-secondary" style={{ fontSize: 11, padding: '3px 9px' }}
                  onClick={() => setDoc(null)}>Close</button>
              </span>
            </div>
            <div style={{ fontSize: 11.5, color: 'var(--text3)', marginBottom: 12 }}>
              {day(doc.session?.opened_at)} · {doc.final ? 'final' : 'mid-shift, nothing counted'}
              {doc.closed === false && doc.final ? ' · this register is still open' : ''}
              {doc.tenders_recorded === false && doc.final
                ? ' · this close recorded only the drawer, so the other tenders are not counted' : ''}
            </div>

            <table style={{ width: '100%', fontSize: 12.5, borderCollapse: 'collapse' }}>
              <thead>
                <tr>{['Tender', 'Expected', 'Counted', 'Difference'].map(h => (
                  <th key={h} style={{ textAlign: h === 'Tender' ? 'left' : 'right', padding: '6px 4px',
                    fontSize: 10.5, textTransform: 'uppercase', color: 'var(--text3)',
                    borderBottom: '1px solid var(--border)' }}>{h}</th>
                ))}</tr>
              </thead>
              <tbody>
                {doc.tenders.rows.map(t => (
                  <tr key={t.key}>
                    <td style={{ padding: '6px 4px', borderBottom: '1px solid var(--border)' }}>
                      {t.label}{t.in_drawer ? ' (drawer)' : ''}{!t.countable ? ' — settles later' : ''}
                    </td>
                    <td style={{ padding: '6px 4px', textAlign: 'right', borderBottom: '1px solid var(--border)' }}>{money(t.expected)}</td>
                    <td style={{ padding: '6px 4px', textAlign: 'right', borderBottom: '1px solid var(--border)' }}>{money(t.counted)}</td>
                    <td style={{ padding: '6px 4px', textAlign: 'right', borderBottom: '1px solid var(--border)',
                      color: t.over_short === 'balanced' ? 'var(--green)' : t.over_short ? 'var(--red)' : 'var(--text3)' }}>
                      {money(t.variance)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            {doc.tenders.unrecognised.length > 0 && (
              <div style={{ marginTop: 10, fontSize: 11.5, color: 'var(--red)' }}>
                Money was rung on a tender this company does not offer:{' '}
                {doc.tenders.unrecognised.map(u => `${u.key} ${money(u.amount)}`).join(', ')}.
              </div>
            )}
            {doc.legs.unclassed > 0 && (
              <div style={{ marginTop: 8, fontSize: 11.5, color: 'var(--text2)' }}>
                {money(doc.legs.unclassed)} came in on {doc.legs.unclassed_keys.join(', ')}, which the
                closing sheet has no cash / card / other class for — reported here rather than counted
                into a leg nobody chose.
              </div>
            )}

            <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border)',
              display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, fontSize: 12.5 }}>
              {[
                ['Opening float', money(doc.opening_float)],
                ['Drawer should hold', money(doc.drawer_expected)],
                ['Sales', String(doc.sales.sales)],
                ['Gross', money(doc.sales.gross)],
                ['Tax', money(doc.sales.tax)],
                ['Net of tax', money(doc.sales.net)],
                ['Discounts', money(doc.sales.discounts)],
                ['Average sale', money(doc.sales.average_sale)],
                ['Refunds', `${doc.sales.refunds} · ${money(doc.sales.refunded_value)}`],
                ['Voids', `${doc.sales.voids} · ${money(doc.sales.voided_value)}`],
              ].map(([k, v]) => (
                <div key={k} style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <span style={{ color: 'var(--text3)' }}>{k}</span><span>{v}</span>
                </div>
              ))}
            </div>

            <div style={{ marginTop: 12, fontSize: 12.5, fontWeight: 600 }}>{doc.sentence}</div>
            <button className="btn btn-primary" style={{ marginTop: 12 }} onClick={() => window.print()}>
              Print
            </button>
        </div>
        </>
      )}
    </div>
  )
}
